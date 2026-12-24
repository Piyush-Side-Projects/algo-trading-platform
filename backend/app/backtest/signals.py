"""What the app would have said about one stock on each past evening, using only the candles known that evening.

For every day the live rules run on the same window the evening scan uses (the last 250 Daily bars and the Weekly
candles built from them, cut at that day), so later prices can never leak into a decision. Two things are kept:

- `signals[day]`: the buy call for the next session: "buy" (at the open) or "limit" (at the 70.5% line), with its stop,
  T1 and final target. Only calls the scanner would have shown (Opportunity / Radar) and no phase or zone rule blocks.
- `events[day]`: structure that changes an open trade that evening: a bearish CHoCH (exit), a bullish BOS with the
  newest confirmed swing low (trail the stop).
- `setups[sweep day]`: how far each dip below a key level got: the first step it failed, on the evening it got furthest.

Signals and setups are worked out for today's rules and for the other rule sets the Test tab compares (rules.py).

This is slow (a few ms to tens of ms per stock per day) but does not depend on the amount, period or index tested, so
the backtest job works it out once, adds one day each evening, and a test only replays the money (simulate.py).
"""
from __future__ import annotations

import hashlib
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from app.analysis.pipeline import AnalysisRequest, DecisionBase
from app.analysis.resample import IST, STEP, weekly
from app.backtest.rules import BY_KEY, CALLED, RuleSet, breakout
from app.backtest.strong import ENTRIES
from app.calls.sizing import MIN_RR, buy_order
from app.config import settings
from app.core.models import Candle
from app.scan.scanner import classify
from app.scan.universe import CRORE, FilterRules, avg_turnover

WINDOW = 250  # Daily bars the evening scan reads (app/jobs/evening.py, analyse)
KEEP_DAYS = 760  # calendar days of calls kept (~2 years)
HISTORY_YEARS = 3  # years of bars kept: the first one is only read, so a 2 year test starts with a full year behind it
WEEKS = 104  # weeks the Weekly trend is read from: as much as the live scan has stored


def ist_day(c: Candle) -> date:
    return c.ts.astimezone(IST).date()


def filter_rules() -> FilterRules:
    return FilterRules(settings.min_turnover_cr, settings.min_price, settings.min_history_days)


@lru_cache
def version() -> str:
    """Changes whenever the shared code or filters behind the calls change, so stored signals are worked out again. The
    rule sets have their own version (rules.py)."""
    root = Path(__file__).resolve().parents[1]
    files = sorted((root / "analysis").glob("*.py")) + [root / "scan" / "scanner.py", root / "scan" / "universe.py",
                                                         root / "calls" / "sizing.py", Path(__file__).resolve()]
    h = hashlib.sha1(repr(vars(filter_rules())).encode())
    for f in files:
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:10]


def _weeks_to(daily: list[Candle], t: int) -> list[Candle]:
    return weekly(daily[:t + 1])[-WEEKS:]


def _bias_code(s) -> str | None:
    """Why the trend step didn't allow a buy: "down" | "flat" | "range" | "half" | "draw"."""
    return s.bias_missing if s.first_failed == "bias" or s.direction != "bullish" else None


def _call(res, min_rr: float = MIN_RR) -> tuple[list | None, list | None]:
    """(signal, setup) of one rule set's decision for the evening."""
    if res.seven_stage is None:
        return None, None
    s = res.seven_stage.current
    setup_day, bias = ist_day(res.candles[s.sweep_index]).isoformat(), _bias_code(s)
    if bias:  # a dip in a falling Weekly trend counts as stopped by the trend, whatever a sell setup did with it
        return None, [setup_day, 0, bias]
    if s.first_failed not in (None, "entry"):  # the 7 steps come first; phase and zone only stop a setup that got there
        return None, [setup_day, s.passed, s.first_failed]
    row, order = classify(res), buy_order(res, min_rr)
    if res.zone_read is not None and res.zone_read.hold_buy:
        blocked = "zone"
    elif res.phase.buy_block:
        blocked = "phase"
    elif row["list"] not in ("opportunity", "radar") or order["action"] == "wait":
        blocked = s.first_failed or "late"
    else:
        blocked = ""
    if blocked:
        return None, [setup_day, s.passed, blocked]
    final = s.final if s.final is not None and s.final > order["price"] else s.t1
    if final is None or final <= order["price"]:
        return None, [setup_day, s.passed, "risk"]
    t1 = s.t1 if s.t1 is not None and order["price"] < s.t1 < final else None
    return [order["action"], order["price"], s.stop, t1, final, setup_day], [setup_day, s.passed, ""]


def tradable(daily: list[Candle], t: int) -> bool:
    """The scan's price and turnover filters on the evening of bar t."""
    rules = filter_rules()
    return (daily[t].close >= rules.min_price
            and avg_turnover(daily[max(0, t + 1 - rules.turnover_days):t + 1], rules.turnover_days) / CRORE >= rules.min_turnover_cr)


def read_day(symbol: str, daily: list[Candle], t: int, req: AnalysisRequest | None = None, weeks: list[Candle] | None = None,
             rules: list[RuleSet] | None = None) -> tuple[dict[str, tuple[list | None, list | None]], list | None, bool]:
    """({rule set: (signal, setup)}, event, tradable) for the evening of bar t. signal = [action, price, stop, t1, final,
    setup day]; setup = [sweep day, steps passed, what stopped it ("" = a buy call)]; event = ["choch"] or ["bos", swing
    low, its day]. A rule set with nothing to say is left out."""
    if t + 1 < filter_rules().min_history_days:
        return {}, None, True
    known, ok = daily[max(0, t + 1 - WINDOW):t + 1], tradable(daily, t)
    req = req or AnalysisRequest(symbol=symbol, interval="1d", bars=WINDOW)
    weeks = weeks or _weeks_to(daily, t)
    base = DecisionBase(symbol, "1d", known, req, ("1w", weeks, STEP["1w"]), setups=ok)
    last = len(known) - 1
    event = None
    today = [e for e in base.external.events if e.index == last]
    if any(e.kind == "CHoCH" and e.direction == "bearish" for e in today):
        event = ["choch"]
    elif any(e.kind == "BOS" and e.direction == "bullish" for e in today):
        lows = [s for s in base.external.swings if s.kind == "low" and s.confirmed_index <= last]
        if lows:
            s = max(lows, key=lambda x: x.confirmed_index)
            event = ["bos", round(s.price, 2), ist_day(known[s.index]).isoformat()]
    out = {}
    for r in (CALLED if rules is None else rules) if ok else []:
        sig, setup = _breakout(base) if r.key == "breakout" else _call(
            base.decide(r.ote, r.tweaks, r.stages, r.liquidity, full=False), r.min_rr)
        if sig or setup:
            out[r.key] = (sig, setup)
    return out, event, ok


def _breakout(base: DecisionBase) -> tuple[list | None, list | None]:
    b = breakout(base.candles)
    if b is None:
        return None, None
    day = ist_day(base.candles[-1]).isoformat()
    if base.trend_at(base.candles[-1].ts) == "bearish":
        return None, [day, 0, "down"]
    return ["buy", *b, day], [day, 7, ""]


def blank(symbol: str) -> dict:
    """first = the first stored candle; days / o / h / l / c / v = the bars of the last HISTORY_YEARS, for the replay; done = the
    days worked out; thin = the days it was under the price or turnover filter. signals / setups are kept per rule set,
    see `view`; a rule set with `before` has still to be worked out for the done days before that one."""
    return {"symbol": symbol, "version": version(), "first": None, "days": [], "o": [], "h": [], "l": [], "c": [], "v": [], "done": [], "thin": [], "events": {},
            "rules": {r.key: _new_rule(r) for r in CALLED}}


def _new_rule(r: RuleSet) -> dict:
    return {"version": r.version, "signals": {}, "setups": {}}


def update_rules(entry: dict) -> dict:
    """Rule sets that are new or changed start over; the others keep their calls. All of them do when the shared code
    changed."""
    if entry.get("version") != version():
        return blank(entry["symbol"])
    kept = entry["rules"]
    entry["rules"] = {r.key: kept[r.key] if kept.get(r.key, {}).get("version") == r.version else {**_new_rule(r), "before": "9999"} for r in CALLED}
    return entry


def view(entry: dict, rule: str = "now", since: str = "9999") -> dict | None:
    """The entry as one rule set sees it: with its `signals` and `setups`; None when that set isn't worked out yet
    for the days from `since` on.
    Bundles from before the rule sets only have today's rules, at the top level."""
    if "rules" not in entry:
        return entry if rule == "now" else None
    source = BY_KEY[rule].calls_from or rule
    if source in ENTRIES:
        return {**entry, "signals": entry["strong"][source], "setups": {}} if "strong" in entry else None
    kept = entry["rules"].get(source)
    if not kept or kept.get("before", "") > since:
        return None
    return {**entry, "signals": kept["signals"], "setups": kept["setups"]}


def refresh_bars(entry: dict, daily: list[Candle]) -> dict:
    """The stock's entry with today's bars. Worked-out days are kept only if the history they were read from is the
    same: a split refetch or a longer history changes past prices, so everything is worked out again."""
    first = ist_day(daily[0]).isoformat()
    cut = (ist_day(daily[-1]) - timedelta(days=HISTORY_YEARS * 366)).isoformat()
    bars = [(d, c) for c in daily if (d := ist_day(c).isoformat()) >= cut]
    now = {d: c.close for d, c in bars}
    old = [(d, x) for d, x in zip(entry["days"], entry["c"]) if d >= cut]
    same = entry["first"] == first and all(now.get(d) == x for d, x in old)
    out = entry if same else blank(entry["symbol"])
    out.update(first=first, days=[d for d, _ in bars], o=[c.open for _, c in bars], h=[c.high for _, c in bars],
               l=[c.low for _, c in bars], c=[c.close for _, c in bars], v=[c.volume for _, c in bars])
    return out


def missing(entry: dict, since: date) -> bool:
    """Is any stored day from `since` on not worked out yet, for any rule set?"""
    start, done = since.isoformat(), entry["done"]
    lag = max((k["before"] for k in entry["rules"].values() if "before" in k), default="")
    return bool({d for d in entry["days"] if d >= start} - set(done)) or any(start <= d < lag for d in done)


def fill(entry: dict, daily: list[Candle], since: date, stop=lambda: False) -> bool:
    """Work out every missing day from `since` on, newest first. False when `stop()` ended it early."""
    done = set(entry["done"])
    start = max(since.isoformat(), entry["days"][0]) if entry["days"] else since.isoformat()
    behind = {k: v for k, v in entry["rules"].items() if "before" in v}
    lag = max((v["before"] for v in behind.values()), default="")
    todo = [(t, d) for t, c in enumerate(daily) if (d := ist_day(c).isoformat()) >= start and (d not in done or d < lag)]
    req = AnalysisRequest(symbol=entry["symbol"], interval="1d", bars=WINDOW)
    base: tuple[date | None, list[Candle], int] = (None, [], 0)  # complete weeks before the week being read
    finished = True
    for t, key in reversed(todo):
        if stop():
            finished = False
            break
        new = key not in done
        rules = CALLED if new else [r for r in CALLED if r.key in behind and key < behind[r.key]["before"]]
        d = date.fromisoformat(key)
        monday = d - timedelta(days=d.weekday())
        if base[0] != monday:
            k = t
            while k > 0 and ist_day(daily[k - 1]) >= monday:
                k -= 1
            base = (monday, weekly(daily[:k]), k)
        calls, ev, liquid = read_day(entry["symbol"], daily, t, req, (base[1] + weekly(daily[base[2]:t + 1]))[-WEEKS:], rules)
        if new:
            if ev:
                entry["events"][key] = ev
            if not liquid:
                entry["thin"].append(key)
            done.add(key)
        for r in rules:
            kept = entry["rules"][r.key]
            sig, setup = calls.get(r.key, (None, None))
            if sig:
                kept["signals"][key] = sig
            if setup:
                old = kept["setups"].get(setup[0])
                if old is None or not setup[2] or (old[1] and setup[1] > old[0]):
                    kept["setups"][setup[0]] = setup[1:]
            if not new:
                kept["before"] = key
    entry["done"] = sorted(done)
    for v in behind.values():
        if not entry["done"] or v["before"] <= entry["done"][0]:
            del v["before"]
    return finished
