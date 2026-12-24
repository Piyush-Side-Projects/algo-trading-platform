"""The backtest job (weekday evenings after the scan): works out what the app would have said about every Nifty 500
stock on each past evening, for the Test tab.

The stocks are split into PARTS shares. On AWS the function calls itself once per share, several at a time, and puts the
results together (lambda_handler.backtest); locally the shares run one after the other. A share stops before its time
limit, saves, and the next run goes on ("partial": true). The last year is done first for every stock, and the Test tab
gets the new result once that is complete.

Only what is missing is worked out: each evening one day, a new or changed rule set only for itself (backtest/rules.py).
When code shared by all rule sets changes, everything is worked out again. The tab shows the previous result meanwhile.
"""
from __future__ import annotations

import hashlib
import logging
import math
import time
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.backtest import lab, results, signals, strong
from app.backtest.report import INDEXES
from app.backtest.rules import CALLED
from app.backtest.store import BundleStore
from app.cloud.candles import CandleStore
from app.cloud.store import Store
from app.data import nse_eod
from app.report.report import NIFTY

log = logging.getLogger(__name__)
JUMP = (0.78, 1.25)  # one day's move outside this is listed in the log
IST = timezone(timedelta(hours=5, minutes=30))
INDICES = {
    "nifty50": "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
    "nifty100": "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv",
    "nifty250": "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv",  # Nifty LargeMidcap 250
    "nifty500": nse_eod.INDEX_LIST_URLS["nifty500"],
}
REFRESH_DAYS = 7
FIRST_PASS_DAYS = 380  # a year of evenings and a few before it, so a 1 year test starts with its orders in place
SAVE_RESERVE_S = 45
SAME_PRICE, GIVE_UP = 0.01, 3  # LongHistory: a difference that means a split; failures after which a share stops asking
PARTS = 20
MERGE_RESERVE_S = 60  # kept free after the shares for putting them together
INDEX_SESSIONS = 520  # two years and the close before them
LAB_RUNS = 6  # at the same time; the account allows 10 functions at once
MIN_LAB_S = 600  # trying the combinations is left to the next run with less time than this
MIN_PART_S = 180  # a share is not started with less time than this left


def load_indices(store: Store, today: date, fetch: Callable[[str], list[dict]], notes: dict[str, str]) -> dict[str, list[dict]]:
    """Members of each index, re-read weekly; the last list is kept when NSE can't be reached."""
    out = {}
    for name, url in INDICES.items():
        old = store.get("INDEX", name)
        if old and "sector" in old["members"][0] and (today - date.fromisoformat(old["refreshed"])).days < REFRESH_DAYS:
            out[name] = old["members"]
            continue
        try:
            rows = [{"symbol": r["symbol"], "isin": r["isin"], "sector": r.get("sector", "")} for r in fetch(url)]
            store.put({"pk": "INDEX", "sk": name, "refreshed": today.isoformat(), "members": rows})
            out[name] = rows
        except (nse_eod.NseError, OSError) as e:
            notes[name] = f"not read: {e}"
            if old:
                out[name] = old["members"]
    return out


class LongHistory:
    """Daily candles over signals.HISTORY_YEARS for the test only, stored apart from the live ones, which stay as they are.
    Upstox is asked once per stock (split-adjusted); after that each evening's new live candle is added. When a price no
    longer matches the live one, a split changed the past, and it is asked again."""

    def __init__(self, candles: CandleStore, today: date, fetch: Callable[[str, date, date], list] | None) -> None:
        self.candles, self.today, self.fetch = candles, today, fetch
        self.name = f"1d-{signals.HISTORY_YEARS}y"
        self.failed: list[str] = []

    def load(self, key: str) -> list:
        live = self.candles.load(key, "1d")
        if not live or self.fetch is None:
            return live
        old = self.candles.load(key, self.name)
        closes = {signals.ist_day(c): c.close for c in live}
        both = [c for c in old if signals.ist_day(c) in closes]
        if not both or abs(both[-1].close / closes[signals.ist_day(both[-1])] - 1) > SAME_PRICE:
            if len(self.failed) >= GIVE_UP:
                return live
            try:
                old = self.fetch(key, self.today - timedelta(days=signals.HISTORY_YEARS * 366), self.today - timedelta(days=1))
            except Exception as e:  # the stock is tested on the live history; the next run asks again
                log.warning("long history of %s failed: %s", key, e)
                self.failed.append(str(e)[:120])
                return live
            if not old:
                return live
            self.candles.save(key, self.name, old, replace=True)
        last = signals.ist_day(old[-1])
        new = [c for c in live if signals.ist_day(c) > last]
        return self.candles.save(key, self.name, [*old, *new], replace=True) if new else old


def upstox_history(key: str, start: date, end: date) -> list:
    from app.data import upstox

    return upstox.fetch_range(upstox.INDEX_KEYS.get(key) or upstox.stock_key(key), "1d", start, end, retries=4)


def part_of(isin: str) -> int:
    return zlib.crc32(isin.encode()) % PARTS


def _pass(stocks: dict[str, dict], members: dict[str, str], history: LongHistory, since: date, new_bars: bool,
          stop: Callable[[], bool], notes: dict[str, str]) -> bool:
    """Work out every missing day from `since` on, for every stock. False when time ran out."""
    for isin, sym in members.items():
        if stop():
            return False
        e = stocks.get(isin)
        if not new_bars and (e is None or not signals.missing(e, since)):
            continue
        daily = history.load(isin)
        if not daily:
            continue
        try:
            stocks[isin] = e = signals.refresh_bars(signals.update_rules(e) if e and e["symbol"] == sym else signals.blank(sym), daily)
            if not signals.fill(e, daily, since, stop):
                return False
        except Exception:  # one bad series must not stop the others; it is left out of tests
            log.exception("backtest signals failed for %s", sym)
            notes[sym] = "could not be read"
            stocks.pop(isin, None)
    return True


def run_part(event: dict, candles: CandleStore, bundles: BundleStore, deadline: float | None = None,
             long_history: Callable[[str, date, date], list] | None = None) -> dict:
    """One share of the stocks. event: part, members {isin: symbol}, today."""
    name, members, today = f"part-{event['part']:02d}", event["members"], date.fromisoformat(event["today"])
    stop = (lambda: time.monotonic() > deadline - SAVE_RESERVE_S) if deadline else (lambda: False)
    notes: dict[str, str] = {}
    history = LongHistory(candles, today, long_history)
    old = (bundles.load(name, fresh=True) or {}).get("stocks", {})
    stocks = {i: old[i] for i in members if i in old}
    first = complete = False
    # One stock's candles at a time: holding all of them would not fit in the Lambda's memory.
    for days_back in (FIRST_PASS_DAYS, signals.KEEP_DAYS):
        complete = _pass(stocks, members, history, today - timedelta(days=days_back), days_back == FIRST_PASS_DAYS, stop, notes)
        first = first or complete
        if not complete:
            break
    bundles.save(name, {"stocks": stocks})
    if history.failed:
        notes[f"long history, part {event['part']}"] = f"{len(history.failed)} failed: {history.failed[0]}"
    year = today - timedelta(days=FIRST_PASS_DAYS)
    current = signals.version()
    return {"part": event["part"], "first": first, "complete": complete, "notes": notes, "stored": len(stocks),
            "ready": sum(1 for e in stocks.values() if e.get("version") == current and e["done"] and not signals.missing(e, year))}


def run_lab(event: dict, bundles: BundleStore) -> dict:
    """The combinations and signs of one index (backtest/lab.py), for every period. event: lab = the index, part = one of
    lab.EXTRAS instead."""
    ready, out, part = bundles.load("ready", fresh=True), {}, event.get("part")
    for months in lab.EXTRAS[part][0] if part else lab.PERIODS:
        try:
            out[f"{event['lab']}:{months}"] = lab.extra(ready, months, event["lab"], part) if part else lab.build(ready, months, event["lab"]).model_dump()
        except ValueError as e:  # nothing stored for this index or period yet
            log.warning("no combinations for %s, %s months: %s", event["lab"], months, e)
    return out


def _lab(stocks: dict, indices: dict, nifty: dict, bundles: BundleStore, invoke: Callable[[dict], dict] | None, deadline: float | None, notes: dict, delivered: int = 0, valued: int = 0) -> bool | None:
    """Try the combinations again when prices, calls or their code changed. True when they were, None when there was no
    time left for it. delivered: how much of the delivery data was there, valued: for how many companies the results were."""
    code = hashlib.sha1(b"".join(f.read_bytes() for f in sorted(Path(lab.__file__).parent.glob("*.py")))).hexdigest()[:10]
    stamp = [code, max(nifty, default=""), sum(len(e["done"]) for e in stocks.values()), sum(len(k["signals"]) for e in stocks.values() for k in e["rules"].values()), delivered, valued]
    old = bundles.load("lab", fresh=True) or {}
    if old.get("stamp") == stamp:
        return False
    if deadline and deadline - time.monotonic() < MIN_LAB_S:
        return None
    call = invoke or (lambda event: run_lab(event, bundles))
    found: dict = {}

    def one(event: dict) -> dict:
        try:
            return call(event)
        except Exception as e:
            if "part" not in event:
                raise
            log.exception("%s failed", event)  # everything else is still worth keeping
            notes[f"{event['part']} {event['lab']}"] = str(e)[:200]
            return {}

    widest = sorted(indices, key=lambda k: -len(indices[k]))  # the longest ones first
    events = [{"lab": k} | ({"part": part} if part else {}) for k in widest for part in (None, *lab.EXTRAS)]
    try:
        with ThreadPoolExecutor(LAB_RUNS if invoke else 1) as pool:
            for r in sorted(pool.map(one, events), key=lambda r: len(next(iter(r.values()), {})), reverse=True):  # the parts go into the main results
                for name, x in r.items():
                    if name in found or "tried" in x:  # a part alone, without its main result, isn't kept
                        found.setdefault(name, {}).update(x)
    except Exception as e:  # the replay itself is saved; the next run tries again
        log.exception("combinations failed")
        notes["combinations"] = str(e)[:200]
        return False
    bundles.save("lab", {"stamp": stamp, "results": found})
    return True


def _each_day(todo: list[str], last: str, fetch: Callable[[date], dict], deadline: float | None, failed: list[str]) -> dict[str, dict]:
    """day -> one NSE file, several at a time. A day without a file is empty; what failed or had no time left is missing."""
    stop = (deadline or math.inf) - MIN_LAB_S

    def one(d: str) -> tuple[str, dict | None]:
        if len(failed) >= GIVE_UP or time.monotonic() > stop:
            return d, None
        try:
            return d, fetch(date.fromisoformat(d))
        except nse_eod.NotPublished:
            return d, {} if d != last else None  # the last session's file may still come
        except Exception as e:
            failed.append(str(e)[:120])
            return d, None

    with ThreadPoolExecutor(8) as pool:
        return {d: got for d, got in pool.map(one, todo) if got is not None}


def _delivery(bundles: BundleStore, sessions: list[str], symbols: set[str], fetch: Callable[[date], dict[str, list[float]]] | None,
              deadline: float | None, notes: dict[str, str]) -> tuple[dict[str, dict[str, list[float]]], bool]:
    """(symbol -> day -> what NSE's delivery file said, more days to load in the next run). Each day is read once."""
    old = bundles.load("delivery", fresh=True) or {"days": [], "stocks": {}}
    have, rows = set(old["days"]), old["stocks"]
    todo = [d for d in reversed(sessions) if d not in have] if fetch else []
    failed: list[str] = []
    late = False
    for d, got in _each_day(todo, sessions[-1], fetch, deadline, failed).items() if todo else ():
        have.add(d)
        for sym in symbols & got.keys():
            rows.setdefault(sym, {})[d] = got[sym]
    if todo:
        first = sessions[0]
        bundles.save("delivery", {"days": sorted(d for d in have if d >= first), "stocks": {k: {d: x for d, x in v.items() if d >= first} for k, v in rows.items()}})
        late = time.monotonic() > (deadline or math.inf) - MIN_LAB_S and len(failed) < GIVE_UP
    notes["delivery"] = f"{len(have)} of {len(sessions)} days" + (f", {len(failed)} failed: {failed[0]}" if failed else "")
    return rows, late


def _indexes(bundles: BundleStore, sessions: list[str], fetch: Callable[[date], dict[str, float]] | None, deadline: float | None,
             notes: dict[str, str]) -> dict[str, dict[str, float]]:
    """report.INDEXES -> day -> close, from NSE's file of all indices. Each day is read once; what is missing waits for the next run."""
    old = bundles.load("indexes", fresh=True) or {}
    names = {key: nse_eod.index_key(name) for key, name in INDEXES if key != "nifty50"}
    if old.get("names") != names:
        old = {"names": names, "days": [], "closes": {}}
    have, closes = set(old["days"]), old["closes"]
    sessions = sessions[-INDEX_SESSIONS:]
    todo = [d for d in reversed(sessions) if d not in have] if fetch else []
    failed: list[str] = []
    for d, got in _each_day(todo, sessions[-1], fetch, deadline, failed).items() if todo else ():
        have.add(d)
        for key, name in names.items():
            if name in got:
                closes.setdefault(key, {})[d] = got[name]
    if todo:
        bundles.save("indexes", {"names": names, "days": sorted(have), "closes": closes})
    if fetch:
        notes["indexes"] = ", ".join(f"{k} {len(closes.get(k, {}))}" for k in names) + f" of {len(sessions)} days" + (f", {len(failed)} failed: {failed[0]}" if failed else "")
    return closes


def _jumps(stocks: dict[str, dict], since: str) -> list[str]:
    """Closes far from the one before: a split or demerger the prices were not adjusted for looks like this, and so does a real crash."""
    return [f"{e['symbol']} {d} {b / a - 1:+.0%}" for e in stocks.values() for d, a, b in zip(e["days"][1:], e["c"], e["c"][1:]) if d >= since and a and not JUMP[0] < b / a < JUMP[1]]


def _headline(bundles: BundleStore) -> dict:
    """The Test tab's main numbers, short enough for the job's log."""
    out = {}
    text = lambda rows, keys: [" ".join(str(r[k]) for k in keys.split()) for r in rows]
    found = (bundles.load("lab", fresh=True) or {}).get("results", {})
    if not any(name.endswith((":12", ":24")) for name in found):
        return out
    out["key return half1 half2 fall trades xirr"] = {name: text(x["compared"], "key return_pct first_half_pct second_half_pct max_drawdown_pct trades xirr_pct") for name, x in found.items()}
    out["why: label, 1st half, 2nd half"] = {name: text(x["why"], "label first second") for name, x in found.items() if name.endswith(":24") or name == "nifty500:12"}
    for name, x in found.items():
        if (l := x.get("calmer")) and l["ways"]:
            out[f"calmer {name}: way return half1 half2 fall trades won streak losing_months worst_month charges without5 [random: return losing worst won] better calmer"] = text(
                l["ways"], "way return_pct first_half_pct second_half_pct fall_pct trades won_pct streak losing_months worst_month_pct charges without5_pct random better_pct calmer_pct")
            if name == "nifty500:24":
                out["months: live nifty"] = [f"{m} {a} {b}" for m, a, b in zip(l["months"], l["live"], l["nifty"])]
                out["bad months: change nifty buys lost young lost_money busiest"] = text(l["bad"], "month change_pct nifty_pct buys lost young lost_money busiest")
    for name, x in found.items():
        if (l := x.get("value")) and l["covered"]:
            money = "key trades won_pct return_pct first_half_pct second_half_pct max_drawdown_pct"
            out[f"value {name}: {l['covered']} with results"] = {
                "account: key trades won return half1 half2 fall random": text(l["money"], money + " random_pct"), "with live": text(l["joined"], money)} | ({
                "ahead: group half sessions cases rose more_than_all beat_middle": text(l["ahead"], "group half sessions cases rose_pct more_pct beat_pct"),
                "today: symbol pe sector_pe under_high turned": text(l["picks"][:40], "symbol pe sector_pe under_high_pct turned")} if name == "nifty500:24" else {})
    row = "key trades return_pct first_half_pct second_half_pct max_drawdown_pct random_pct"
    for name, x in found.items():
        if l := x["profile"]:
            out[f"volume profile {name}"] = {
                "alone: key half calls won r other_r luck": text(l["alone"], "key half calls won_pct r other_r luck_pct"), "untouched POC: half cases reached others": text(l["magnets"], "half cases reached_pct other_pct"),
                "account: key trades return half1 half2 fall random": text(l["money"], row), "with live": text(l["joined"], row),
                "live filtered: + skipped, as many at random, beats": text(l["filters"], row + " skipped skip_pct beats_pct")}
    out["proof: way runs middle worst10 fall better gain by_start"] = {name: text(x["proof"], "way runs middle_pct worst_pct fall_pct better_pct gain_pct by_start") for name, x in found.items() if x["proof"]}
    filters = "label skipped losers winners r luck_pct best trades return_pct first_half_pct second_half_pct max_drawdown_pct random_pct"
    for name, x in found.items():
        if (l := x["avoided"]) and l["live"]:
            out[f"order {name}: label trades return half1 half2 fall beats"] = text(l["orders"], "label trades return_pct first_half_pct second_half_pct max_drawdown_pct beats_pct")
            if name == "nifty500:24":  # the log has room for one index
                out[f"losses {name}: label skipped losers winners r luck best10 trades return half1 half2 fall random"] = [f"{l['calls']} calls, won {l['won_pct']}%, average {l['average_r']} R",
                                                                                                                      *text([l["live"], *l["learned"], *l["usual"]], filters)]
                out["indicators: key winners losers r won, by half"] = text(l["splits"], "key winners losers r won")
    out["levers: key trades return half1 half2 fall random"] = {name: text(x["levers"], "key trades return_pct first_half_pct second_half_pct max_drawdown_pct random_pct") for name, x in found.items() if x["levers"]}
    out["live setup owned on a price jump"] = {name: x["jumped"] for name, x in found.items() if x["jumped"]}
    out["gauged: key trades return half1 half2 fall random"] = {name: text(x["gauged"], "key trades return_pct first_half_pct second_half_pct max_drawdown_pct random_pct") for name, x in found.items() if x["gauged"]}
    if two := found.get("nifty500:24"):
        out["gauges: gauge group half evenings calls up20 stopped widestopped"] = text(two["gauges"], "gauge group half evenings calls up_pct stopped_pct wide_stopped_pct")
        out["market: kind half evenings nifty stock calls up20 stopped widestopped leading other best sectors"] = text(two["kinds"], "kind half evenings nifty_pct stock_pct calls up_pct stopped_pct wide_stopped_pct leading_up_pct other_up_pct best_up_pct sectors")
    out["large companies"] = (found.get("nifty500:24") or {}).get("large", [])
    for name, x in found.items():
        universe, months = name.split(":")
        if months not in ("12", "24") or universe != "nifty500" and months == "12":
            continue
        row = "key calls no_money trades first_half_pct second_half_pct max_drawdown_pct"
        out[f"{universe} {months}m"] = {
            "passed": f"{x['passed']}/{x['tried']}", "checks " + row: text(x["checks"], row), "best " + row: text(x["combos"], row),
            "exits key trades return half1 half2 fall cost sold back fell stayed": text(x["stay_exits"], "key trades return_pct first_half_pct second_half_pct fall cost sold back_pct fell_pct stayed"),
            "holds (early better %s of %s) key buys average middle won half1 half2 worst days open" % (x["early_better_pct"], x["early_breaks"]): text(x["stay_holds"], "key buys average_pct middle_pct won_pct first_half_pct second_half_pct worst_pct days open")}
        if universe == "nifty500":
            out[f"{universe} {months}m"] |= {
                "ideas " + row + " win needs fullrisk": text(x["ideas"], row + " win_rate_pct needed_win_pct full_risk_pct"),
                "bottoms key cases above held needs half1 half2 timed cases late left": text(x["bottoms"], "key cases above_pct held_pct needs_pct first_half_pct second_half_pct timed_pct timed_cases late_pct left_pct"),
                "early key calls trades late caught win needs return drawdown": text(x["early"], "key calls trades late_pct rallies_bought win_rate_pct needed_win_pct return_pct max_drawdown_pct"),
                "prints (any quiet evening %s) before all rose half1 half2" % x["prints_up_pct"]: text(x["prints"] + x["print_groups"], "label rallies_pct all_pct up_pct first_half_pct second_half_pct"),
                "stay market_up cases back fell higher after low half1 half2 (swap %s)" % x["swap_pct"]: text(x["stay_dips"], "label market_up cases back_pct fell_pct higher_pct after_pct low_pct first_half_pct second_half_pct"),
                "luck": [f"{r['key']} {r['return_pct']} order {list(r['order'].values())} missed {list(r['missed'].values())}" for r in x["luck"]],
                "losses key losers wasup roselater fell stop lost": text(x["losses"], "key losers was_up_pct rose_later_pct fell_pct stop_pct lost_pct"),
                "money (amounts, then extra)": text(x["money"], "key returns base_profit base_year_pct base_drawdown_pct times in_pct extra_profit extra_year_pct drawdown_pct")}
    return out


def run(store: Store, candles: CandleStore, bundles: BundleStore, today: date | None = None, deadline: float | None = None,
        fetch: Callable[[str], list[dict]] = nse_eod.fetch_index_list, invoke: Callable[[dict], dict] | None = None, parallel: int = 1,
        long_history: Callable[[str, date, date], list] | None = None, delivery: Callable[[date], dict[str, list[float]]] | None = None,
        index_closes: Callable[[date], dict[str, float]] | None = None, fundamentals: Callable | None = None,
        shares: Callable[[date], dict[str, int]] | None = None) -> dict:
    """fundamentals, shares: yearly results and share counts (results.py). index_closes: fetches one day's closes of all indices. delivery: fetches one day's delivery file (footprints.py). long_history: fetches a stock's candles between two days (LongHistory). deadline: time.monotonic() value at which the function would be cut off. invoke: runs one part somewhere else
    (a Lambda of its own), `parallel` at a time; without it the parts run here, one after the other."""
    started = time.monotonic()
    today = today or datetime.now(IST).date()
    notes: dict[str, str] = {}
    indices = load_indices(store, today, fetch, notes)
    members = {m["isin"]: m["symbol"] for rows in indices.values() for m in rows}
    if not members:
        return {"error": "no index list yet", "notes": notes}
    parts: dict[int, dict[str, str]] = {}
    for isin, sym in members.items():
        parts.setdefault(part_of(isin), {})[isin] = sym
    done: dict[int, dict] = {}

    def one(n: int) -> dict:
        left = deadline - time.monotonic() if deadline else None
        if left is not None and left < MIN_PART_S:
            return {"part": n, "first": False, "complete": False, "ready": 0, "stored": 0, "notes": {}}
        event = {"part": n, "members": parts[n], "today": today.isoformat()}
        if invoke is None:
            return run_part(event, candles, bundles, deadline, long_history)
        try:
            return invoke({**event, "seconds": left - MERGE_RESERVE_S if left is not None else None})
        except Exception as e:  # its work so far is saved; the next run goes on
            log.exception("backtest part %s failed", n)
            return {"part": n, "first": False, "complete": False, "ready": 0, "stored": 0, "notes": {f"part {n}": str(e)[:200]}}

    with ThreadPoolExecutor(parallel if invoke else 1) as pool:
        for f in as_completed([pool.submit(one, n) for n in sorted(parts)]):
            r = f.result()
            done[r["part"]] = r
            notes.update(r["notes"])
            bundles.save("building", {"stocks_ready": sum(x["ready"] for x in done.values()), "stocks_total": len(members)})
    first, complete = (all(r[k] for r in done.values()) for k in ("first", "complete"))
    ready = sum(r["ready"] for r in done.values())
    calls: dict[str, int] = {}
    tried, later = False, False
    if first and any(r["stored"] for r in done.values()):
        stocks: dict[str, dict] = {}
        for n in parts:
            stocks.update((bundles.load(f"part-{n:02d}", fresh=True) or {}).get("stocks", {}))
        nifty = {signals.ist_day(c).isoformat(): c.close for c in LongHistory(candles, today, long_history).load(NIFTY)}
        kept, waiting = _delivery(bundles, sorted(nifty), {m["symbol"] for rows in indices.values() for m in rows}, delivery, deadline, notes)
        market = strong.enrich(stocks, nifty, {m["isin"]: m.get("sector", "") for rows in indices.values() for m in rows}, kept)
        data, unread = results.collect(bundles, members, today, fundamentals, shares, deadline - MIN_LAB_S if deadline else None, notes)
        waiting = waiting or unread
        valued = results.attach(stocks, {m["isin"]: m.get("sector", "") for rows in indices.values() for m in rows}, data)
        others = _indexes(bundles, sorted(nifty), index_closes, deadline, notes)
        bundles.save("ready", {"stocks": stocks, "market": market, "indices": {k: [m["isin"] for m in v] for k, v in indices.items()}, "as_of": today.isoformat(),
                               "stocks_ready": ready, "stocks_total": len(members),
                               "nifty": nifty, "indexes": others})
        bundles.save("building", {"stocks_ready": len(members), "stocks_total": len(members)})
        calls = {r.key: sum(len({s[5] for s in e["rules"][r.key]["signals"].values()}) for e in stocks.values()) for r in CALLED}
        if complete and not waiting:
            if jumps := _jumps(stocks, (today - timedelta(days=2 * 366)).isoformat()):
                notes["price jumps"] = f"{len(jumps)}: " + "; ".join(jumps[:80])
            tried = _lab(stocks, indices, nifty, bundles, invoke, deadline, notes, sum(len(v) for v in kept.values()), valued)
            later = tried is None
        later = later or waiting
    return {"as_of": today.isoformat(), "partial": not complete or later, "stocks_ready": ready, "stocks_total": len(members),
            "no_candles": len(members) - sum(r["stored"] for r in done.values()), "setups_with_a_call": calls.get("now", 0),
            "calls_by_rules": calls, "combinations_updated": bool(tried), "seconds": round(time.monotonic() - started), "parallel": parallel, "notes": notes, "results": _headline(bundles)}
