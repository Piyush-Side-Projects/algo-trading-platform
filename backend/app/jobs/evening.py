"""The evening job (6:30 PM IST on weekdays, EventBridge Scheduler on AWS).

1. Universe (weekly, or when none is stored): the Nifty 200 list from NSE (symbol, ISIN, sector), the Kite and Upstox
   instrument masters joined on ISIN, then the hard filters in app/scan/universe.py.
2. Daily candles for every Nifty 200 stock from today's NSE bhavcopy (one file covers all). A stock seen for the first
   time, or with a gap in its history, is backfilled from Upstox (split-adjusted). A new NSE bar that gaps more than 35%
   from the last close looks like a split / bonus, so the adjusted history is refetched from Upstox. If NSE can't be
   reached, Upstox's daily bar is used and flagged.
3. 1h candles from Upstox for universe members only (about 8 months on first load, then the last few days); 4H is
   built from them (9:15-13:15 and 13:15-15:30).
4. The live rules (app/calls/breakout.py) on all index stocks at once -> Opportunity (a buy for the next open) / Radar (one step
   away) / Universe. The Daily analysis adds the market phase, which never changes a buy. Badges: sector, results soon, F&O ban.
5. Nifty 50 daily closes (NSE index files, Upstox if they fail) for the Report benchmark.
6. Save the scan; write a call for every Opportunity and an alert for each buy the account has room for (once per stock and
   evening, so a retried job never alerts twice); a digest alert; a data alert when sources failed.

Candles are stored per ISIN as Parquet (S3); everything else is state in DynamoDB.

The first run backfills history for every stock, so downloads run in parallel threads, Upstox is skipped for the rest
of the run after repeated failures, and the job watches a time budget: when
the Lambda is close to its 15-minute limit it stops downloading, still saves a scan from what it has, and returns
"partial": true so the caller runs it again (the next run continues where this one stopped).
Every series carries a data-quality flag: {"status": "ok" | "stale" | "missing", "source", "last", "note"}.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from app.analysis.pipeline import AnalysisRequest
from app.backtest.signals import ist_day
from app.backtest.store import BundleStore
from app.calls import breakout
from app.calls.breakout import BuyOrder
from app.calls.sizing import rupees
from app.cloud.candles import CandleStore
from app.cloud.store import Store
from app.config import settings
from app.core.models import Candle
from app.data import instruments, nse_eod, upstox
from app.data.nse_eod import BhavRow
from app.data.stored import StoredDataProvider
from app.scan import universe as uni
from app.scan.scanner import LISTS, SETUP_FIELDS, classify

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
SPLIT_GAP = 0.35
WORKERS = 8                 # parallel downloads (I/O bound)
HISTORY_TRIP = 8            # consecutive Upstox failures that switch it off for the rest of the run
RESERVE_S = 150             # seconds kept back for the analysis and saving the scan
HISTORY_PARALLEL = 4        # Upstox calls at once (app/data/upstox.py also spaces them under its rate limit)
NSE_WORKERS = 4             # parallel NSE archive downloads
HISTORY_DAYS = 760          # calendar days of NSE daily files to load (~2 years, about 520 sessions)
HISTORY_TARGET = 500        # sessions (~2 years) a stock should have before the NSE backfill stops for it
SOFT_SOURCES = {"results_calendar"}  # badge-only data (results soon)
BACKFILL_BELOW = 500        # stored daily bars (~2 years) under which Upstox is asked for the full adjusted history (4 years)


class _Serialized:
    """Calls into the state store one at a time: boto3 resources (DynamoStore) aren't thread-safe."""

    def __init__(self, inner) -> None:
        self._inner, self._lock = inner, threading.Lock()

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def call(*a, **kw):
            with self._lock:
                return attr(*a, **kw)
        return call


class OutOfTime(Exception):
    """The run's download budget is spent; the next run continues."""


@dataclass
class Sources:
    """Every outside fetch, so tests (and a future Upstox / Kite data source) can swap them."""
    bhavcopy: Callable[[date], dict[str, BhavRow]] = nse_eod.fetch_bhavcopy
    history: Callable[..., list[Candle]] = upstox.fetch  # (instrument key, interval, rng)
    index_list: Callable[[], list[dict]] = lambda: nse_eod.fetch_index_list(
        nse_eod.INDEX_LIST_URLS.get(settings.universe_index, nse_eod.NIFTY200_URL))
    surveillance: Callable[[], set[str]] = nse_eod.fetch_surveillance
    results: Callable[..., dict[str, str]] = nse_eod.fetch_results_calendar  # (symbol -> company name)
    fo_ban: Callable[[date], set[str]] = nse_eod.fetch_fo_ban
    index_close: Callable[[date], Candle | None] = nse_eod.fetch_index_close
    kite_master: Callable[[], dict[str, dict]] = instruments.fetch_kite
    upstox_master: Callable[[], dict[str, dict]] = instruments.fetch_upstox


def ist_date(ts: datetime) -> date:
    return ts.astimezone(IST).date()


def _after_last_split(series: list[Candle]) -> list[Candle]:
    """The bars after the last overnight move over SPLIT_GAP (unadjusted split / bonus); the series itself if none."""
    for i in range(len(series) - 1, 0, -1):
        prev = series[i - 1].close
        if prev and abs(series[i].open / prev - 1) > SPLIT_GAP:
            return series[i:]
    return series


def _try(fn, *args, label: str, notes: dict[str, str]):
    try:
        out = fn(*args)
        notes[label] = "ok"
        return out
    except nse_eod.NotPublished as e:
        notes[label] = f"not published: {e}"
    except (nse_eod.NseError, instruments.InstrumentError, upstox.UpstoxError, OSError) as e:
        notes[label] = f"not checked: {e}"
    return None


class EveningJob:
    def __init__(self, store: Store, candles: CandleStore, today: date | None = None, sources: Sources | None = None,
                 deadline: float | None = None, workers: int = WORKERS,
                 bundles: BundleStore | None = None, held: Callable[[], list[str]] = list,
                 orders: Callable[[list[dict]], list[BuyOrder]] | None = None) -> None:
        """deadline: time.monotonic() value after which no new downloads start (None = no limit).
        bundles: where the evening's comparison with the market is kept for the sell rule (breakout.BUNDLE).
        held: symbols of the open trades, kept up to date also when they left the index.
        orders(scan rows) -> tonight's buys with their share counts (breakout.plan_orders on the real account)."""
        self.bundles, self.held, self.orders = bundles or BundleStore(), held, orders
        self.store, self.candles, self.src = _Serialized(store), candles, sources or Sources()
        self.deadline, self.workers = deadline, workers
        self._hist_fails, self._hist_off, self._lock = 0, "", threading.Lock()
        self._hist_slots = threading.Semaphore(HISTORY_PARALLEL)
        self.skipped: set[str] = set()
        self.surveillance: set[str] = set()
        self.today = today or datetime.now(IST).date()
        self.provider = StoredDataProvider(store, candles, remember_missing=False)
        self.bhav: dict[str, BhavRow] = {}
        self._upstox_by_symbol: dict[str, str] | None = None
        self._recent_bhav: dict[str, BhavRow] | None = None
        self.notes: dict[str, str] = {}
        self.rules = uni.FilterRules(settings.min_turnover_cr, settings.min_price, settings.min_history_days)

    # ---------- outside fetches ----------
    def history(self, key: str, interval: str, rng: str | None = None) -> list[Candle]:
        """self.src.history (Upstox) with the time budget and a breaker: after HISTORY_TRIP failures in a row, stop
        asking. key: an ISIN, or an Upstox index key."""
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise OutOfTime()
        if self._hist_off:
            raise upstox.UpstoxError(self._hist_off)
        key = key if "|" in key else upstox.stock_key(key)
        try:
            with self._hist_slots:
                out = self.src.history(key, interval, rng)
        except upstox.UpstoxError as e:
            with self._lock:
                self._hist_fails += 1
                if self._hist_fails >= HISTORY_TRIP and not self._hist_off:
                    self._hist_off = f"skipped: Upstox failed {HISTORY_TRIP} times in a row ({e})"
                    self.notes["upstox_history"] = self._hist_off
            raise
        with self._lock:
            self._hist_fails = 0
        return out

    def _parallel(self, fn, items: list[dict]) -> list:
        if self.workers <= 1 or len(items) <= 1:
            return [fn(i) for i in items]
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            return list(pool.map(fn, items))

    # ---------- universe ----------
    def candidates(self) -> list[dict]:
        """Nifty 200 (or ALGO_UNIVERSE symbols), each with its ISIN; saved as instruments."""
        custom = [s.strip().upper() for s in settings.universe.split(",") if s.strip()]
        rows = None if custom else _try(self.src.index_list, label=f"{settings.universe_index}_list", notes=self.notes)
        if rows is None:
            prev = self.store.universe()
            if prev and not custom:
                return prev["candidates"]
            by_sym = {s: r.isin for s, r in self.bhav.items()}
            rows = [{"symbol": s, "isin": by_sym.get(s) or self.store.isin_for(s) or s, "name": "", "sector": ""}
                    for s in (custom or uni.STARTER)]
        for r in rows:
            self.store.save_instrument(r["isin"], symbol=r["symbol"], name=r.get("name") or None, sector=r.get("sector") or None)
        return [{k: r.get(k, "") for k in ("symbol", "isin", "name", "sector")} for r in rows]

    def extra_candidates(self, cands: list[dict]) -> list[dict]:
        """Stocks outside the universe that the app opened (open positions): daily bars only, never scanned or
        filtered. ISIN from today's bhavcopy, else the stored lookup; one that can't be found yet waits a day."""
        have = {c["symbol"] for c in cands}
        out = []
        for sym in dict.fromkeys([*self.store.extras(), *self.held()]):
            if sym in have:
                continue
            isin = self._isin_for(sym)
            if not isin:
                self.notes.setdefault("extras", "")
                self.notes["extras"] = (self.notes["extras"] + f" {sym}: no ISIN yet;").strip()
                continue
            self.store.save_instrument(isin, symbol=sym)
            out.append({"symbol": sym, "isin": isin, "name": "", "sector": ""})
        return out

    def _isin_for(self, sym: str) -> str | None:
        """ISIN of an NSE symbol: today's bhavcopy, the stored lookup, the Upstox instrument master (it carries the
        ISIN by trading symbol), then the latest bhavcopy of the past week (on weekends and holidays there is none
        for today). Kite's master has no ISIN column, so it can't help here."""
        if sym in self.bhav and self.bhav[sym].isin:
            return self.bhav[sym].isin
        if isin := self.store.isin_for(sym):
            return isin
        if self._upstox_by_symbol is None:
            master = _try(self.src.upstox_master, label="upstox_instruments", notes=self.notes) or {}
            self._upstox_by_symbol = {v.get("upstox_symbol"): k for k, v in master.items() if v.get("upstox_symbol")}
        if isin := self._upstox_by_symbol.get(sym):
            return isin
        if self._recent_bhav is None:
            self._recent_bhav = {}
            for back in range(1, 8):
                day = self.today - timedelta(days=back)
                if day.weekday() >= 5:
                    continue
                try:
                    self._recent_bhav = self.src.bhavcopy(day) or {}
                except Exception:
                    continue
                if self._recent_bhav:
                    break
        row = self._recent_bhav.get(sym)
        return row.isin if row and row.isin else None

    def sync_instruments(self, cands: list[dict]) -> None:
        sym_isin = {s: r.isin for s, r in self.bhav.items() if r.isin} | {c["symbol"]: c["isin"] for c in cands}
        kite = _try(self.src.kite_master, label="kite_instruments", notes=self.notes) or {}
        upstox = _try(self.src.upstox_master, label="upstox_instruments", notes=self.notes) or {}
        joined = instruments.join_on_isin(sym_isin, kite, upstox)
        for c in cands:
            if c["isin"] in joined:
                self.store.save_instrument(c["isin"], **joined[c["isin"]])

    def refresh_universe(self, cands: list[dict], force: bool = False) -> dict:
        prev = self.store.universe()
        surv = _try(self.src.surveillance, label="asm_gsm", notes=self.notes)
        self.surveillance = surv if surv is not None else set((prev or {}).get("surveillance") or [])
        flagged = sorted(self.surveillance & {c["symbol"] for c in cands})
        # surveillance is read every evening: a stock that goes under it, or comes out, doesn't wait for the weekly filters
        due = (force or not prev or not prev.get("members") or prev.get("rules") != vars(self.rules) or (surv is not None and prev.get("surveillance") != flagged)
               or (self.today - date.fromisoformat(prev["refreshed"])).days >= settings.universe_refresh_days)
        if not due and prev.get("candidates") == cands:
            return prev
        if any(k.endswith(":1d") or k.startswith("nse:") for k in self.skipped):
            # history isn't fully loaded yet: filtering now would drop stocks for too little history and keep them out for
            # a week. Use the last universe if there is one, else filter this run only without saving it.
            if prev:
                return prev
        self.sync_instruments(cands)
        series = {s: r.series for s, r in self.bhav.items()} if self.bhav else None
        daily = {c["isin"]: self.candles.load(c["isin"], "1d") for c in cands}
        members, excluded = uni.apply_filters(cands, daily, uni.FilterInputs(series, self.surveillance if surv is not None or flagged else None), self.rules)
        state = {"refreshed": self.today.isoformat(), "candidates": cands, "members": members, "excluded": excluded, "surveillance": flagged,
                 "checks": {"series": "ok" if series is not None else "not checked: no bhavcopy today",
                            "asm_gsm": self.notes.get("asm_gsm", "not checked")},
                 "rules": vars(self.rules)}
        if any(k.endswith(":1d") or k.startswith("nse:") for k in self.skipped):
            pass  # partly loaded: filter this run only, the next run refilters
        elif not self._universe_trustworthy(state, cands):
            self.notes["universe"] = "not saved: most stocks lack daily history (data sources failed); next run refilters"
        else:
            self.store.save_universe(state)
        return state

    # ---------- candles ----------
    def backfill_from_nse(self, cands: list[dict]) -> None:
        """Daily history from NSE's own daily files (one file = every stock for one day), for stocks with short history.
        It needs no outside account and is one request per day for every stock. NSE prices aren't split-adjusted, so a series is cut
        after its last >35% overnight gap (a split or bonus) rather than mixing pre- and post-split prices."""
        from app.report.report import NIFTY
        short = {c["symbol"]: c["isin"] for c in cands if len(self.candles.load(c["isin"], "1d")) < HISTORY_TARGET}
        need_index = len(self.candles.load(NIFTY, "1d")) < HISTORY_TARGET
        if not short and not need_index:
            return
        ingested = self.store.get("BHAV#INGESTED", "STATE") or {}
        # days already read count only for the stocks they were read for: new stocks (a wider index) start over
        done = set(ingested.get("days", [])) if set(short) <= set(ingested.get("symbols", [])) else set()
        days = [d for d in (self.today - timedelta(days=i) for i in range(1, HISTORY_DAYS))
                if d.weekday() < 5 and d.isoformat() not in done]
        if not days:
            return

        def one(d: date):
            if self.deadline is not None and time.monotonic() > self.deadline:
                self.skipped.add(f"nse:{d}")
                return d, None
            try:
                rows = self.src.bhavcopy(d)
            except nse_eod.NotPublished:
                return d, {}  # holiday
            except (nse_eod.NseError, OSError) as e:
                log.warning("NSE file %s failed: %s", d, e)
                return d, None
            out = {s: r.candle for s, r in rows.items() if s in short and r.series == "EQ"}
            if need_index:
                try:
                    bar = self.src.index_close(d)
                    if bar:
                        out[NIFTY] = bar
                except (nse_eod.NseError, OSError) as e:
                    log.warning("NSE index file %s failed: %s", d, e)
            return d, out

        with ThreadPoolExecutor(max_workers=NSE_WORKERS) as pool:
            got = list(pool.map(one, days))
        bars: dict[str, list[Candle]] = {s: [] for s in short} | {NIFTY: []}
        ok_days = []
        for d, rows in got:
            if rows is None:
                continue
            ok_days.append(d.isoformat())
            for s, c in rows.items():
                bars.setdefault(s, []).append(c)
        failed = sum(1 for _, r in got if r is None) - sum(1 for k in self.skipped if k.startswith("nse:"))
        self.notes["nse_history"] = f"ok: {len(ok_days)} of {len(days)} daily files" + (f", {failed} failed" if failed else "")
        if bars[NIFTY]:
            self.candles.save(NIFTY, "1d", bars[NIFTY])
            self.notes["nifty50"] = "ok"
        for s, isin in short.items():
            if not bars[s]:
                continue
            have = {ist_date(c.ts) for c in self.candles.load(isin, "1d")}  # Upstox's stay: they are split-adjusted
            series = self.candles.save(isin, "1d", [c for c in bars[s] if ist_date(c.ts) not in have])
            cut = _after_last_split(series)
            if cut is not series:
                self.candles.save(isin, "1d", cut, replace=True)
        syms = set(short) | (set(ingested.get("symbols", [])) if done else set())
        self.store.put({"pk": "BHAV#INGESTED", "sk": "STATE", "days": sorted(done | set(ok_days))[-HISTORY_DAYS:],
                        "symbols": sorted(syms)})

    def _universe_trustworthy(self, state: dict, cands: list[dict]) -> bool:
        """False when most stocks failed the history rule: that's missing data, not short-listed stocks."""
        short = sum(1 for e in state["excluded"] if any("daily bars" in r for r in e.get("reasons", [])))
        return short <= len(cands) // 2
    def update_daily(self, c: dict) -> dict:
        isin, sym = c["isin"], c["symbol"]
        stored = self.candles.load(isin, "1d")
        row = self.bhav.get(sym)
        new = row.candle if row and row.series == "EQ" else None
        source, note = "nse", ""
        # gap check: a new NSE bar more than a week after the last stored bar means missing history
        gap = bool(stored) and (self.today - ist_date(stored[-1].ts)).days > 7
        if len(stored) < BACKFILL_BELOW or gap:
            try:
                stored = self.candles.save(isin, "1d", self.history(isin, "1d"), replace=not gap)
                source, note = "upstox", "history backfilled from Upstox (split-adjusted)"
            except upstox.UpstoxError as e:
                note = f"backfill failed: {e}"
        if new and (not stored or ist_date(new.ts) > ist_date(stored[-1].ts)):
            last = stored[-1] if stored else None
            jump = abs(new.open / last.close - 1) if last and last.close else 0
            if jump > SPLIT_GAP:
                try:
                    stored = self.candles.save(isin, "1d", self.history(isin, "1d"), replace=True)
                    source, note = "upstox", f"{jump:.0%} gap: split/bonus suspected, adjusted history refetched"
                except upstox.UpstoxError as e:
                    stored = self.candles.save(isin, "1d", [new])
                    note = f"{jump:.0%} gap looks like a split/bonus but Upstox failed ({e}); history unadjusted"
            else:
                stored = self.candles.save(isin, "1d", [new])
        elif not new and not self.notes.get("bhavcopy", "").startswith(("ok", "not published")):
            try:  # NSE unreachable: take Upstox's last few daily bars instead
                stored = self.candles.save(isin, "1d", self.history(isin, "1d", "5d"))
                source, note = "upstox", "NSE unreachable; Upstox daily bar used"
            except upstox.UpstoxError as e:
                note = f"NSE and Upstox both failed ({e})"
        if not stored:
            q = {"status": "missing", "source": source, "last": None, "note": note or "no daily data"}
        else:
            last_day = ist_date(stored[-1].ts)
            holiday = self.notes.get("bhavcopy", "").startswith("not published")
            q = {"status": "ok" if last_day >= self.today or holiday else "stale", "source": source, "last": last_day.isoformat(),
                 "note": note or ("no bhavcopy today (holiday?)" if holiday and last_day < self.today else "")}
        self.store.set_quality(isin, "1d", q)
        return q

    def update_index(self) -> None:
        """Nifty 50 daily bars for the Report's benchmark, from NSE's index close files (history: backfill_index);
        Upstox only if NSE fails."""
        from app.report.report import NIFTY
        stored = self.candles.load(NIFTY, "1d")
        try:
            bar = self.src.index_close(self.today)
            if bar:
                self.candles.save(NIFTY, "1d", [bar])
            self.notes["nifty50"] = "ok" if len(self.candles.load(NIFTY, "1d")) >= 200 else "ok: history still loading"
            return
        except nse_eod.NotPublished:
            if len(stored) >= 200:
                self.notes["nifty50"] = "ok"
                return
        except (nse_eod.NseError, OSError) as e:
            log.warning("NSE index file failed: %s", e)
        try:
            self.candles.save(NIFTY, "1d", self.history(upstox.INDEX_KEYS["^NSEI"], "1d", None if len(stored) < 200 else "1mo"))
            self.notes["nifty50"] = "ok"
        except OutOfTime:
            self.notes["nifty50"] = "not checked: out of time, next run"
        except upstox.UpstoxError as e:
            self.notes["nifty50"] = f"not checked: {e}"

    def update_hourly(self, c: dict, daily_last: str | None) -> dict:
        isin, sym = c["isin"], c["symbol"]
        stored = self.candles.load(isin, "1h")
        rng = None  # the full ~730 days
        if stored:
            gap = (self.today - ist_date(stored[-1].ts)).days
            rng = "5d" if gap <= 4 else "60d" if gap <= 55 else None
        note = ""
        try:
            stored = self.candles.save(isin, "1h", self.history(isin, "1h", rng))
        except upstox.UpstoxError as e:
            note = f"Upstox 1h failed: {e}"
        if not stored:
            q = {"status": "missing", "source": "upstox", "last": None, "note": note or "no 1h data"}
        else:
            last = ist_date(stored[-1].ts).isoformat()
            ok = daily_last is None or last >= daily_last
            q = {"status": "ok" if ok else "stale", "source": "upstox", "last": last,
                 "note": note or ("" if ok else f"1h bars end {last}, daily ends {daily_last}")}
        self.store.set_quality(isin, "4h", q)
        return q

    # ---------- analysis ----------
    def analyse(self, sym: str, interval: str):
        from app.api.routes import analysis  # the same code path as the UI's /api/analysis
        return analysis(AnalysisRequest(symbol=sym, interval=interval, bars=250), self.provider)

    def read_breakouts(self, cands: list[dict], extras: list[dict], excluded: list[dict], as_of: str) -> dict:
        """The live rules on every index stock, also those under this week's filters: "strongest" is read against all of them, as in
        the test, which checks price and turnover on the evening itself."""
        from app.report.report import NIFTY
        load = lambda c: breakout.entry(c["symbol"], self.candles.load(c["isin"], "1d"))
        stocks = {c["isin"]: e for c, e in zip(cands, self._parallel(load, cands))}
        nifty = {ist_day(c).isoformat(): c.close for c in self.candles.load(NIFTY, "1d")}
        barred = {e["symbol"] for e in excluded if any(w.startswith(("series", "under ASM")) for w in e.get("reasons", []))}
        out = breakout.read_market(stocks, nifty, {c["isin"]: c.get("sector") or "" for c in cands}, as_of, [load(c) for c in extras], barred)
        old = self.bundles.load(breakout.BUNDLE, fresh=True)
        self.bundles.save(breakout.BUNDLE, {"as_of": as_of, "against": breakout.keep_past(old, out["against"])})
        return out

    def scan_member(self, m: dict, dq: dict, results, fo_ban, hq: dict, read: dict | None) -> dict:
        """`read`: the stock's row from the live rules. The chart analysis only adds context."""
        sym = m["symbol"]
        base = {"isin": m["isin"], "sector": m.get("sector"), "badges": uni.badges(sym, m.get("sector"), self.today, results, fo_ban)}
        if dq["status"] == "missing" or read is None:
            return {"symbol": sym, "list": "universe", "reason": "No daily data.", "data": {"1d": dq, "4h": hq}, **base}
        chart = classify(self.analyse(sym, "1d"))
        for k in (*SETUP_FIELDS, "zone_state", "zone_label"):  # the old setup's levels: not part of the live rules
            chart.pop(k, None)
        return {**chart, **read, **base, "data": {"1d": dq, "4h": hq}}

    def own_stocks(self, cands: list[dict], extras: list[dict], have: set[str]) -> tuple[list[dict], dict[str, str]]:
        """Stocks the Universe shows besides the index's own: held ones, always, and the Multibagger list, unless one is trade-to-trade
        or under ASM / GSM (symbol -> why, second). The price and turnover filters are for breakout buys, which these never are."""
        from app.growth.book import LIST
        followed = [r["sk"] for r in self.store.query(LIST) if r.get("stage") == "watching"]
        held = list(self.held())
        known = {c["symbol"]: c for c in [*extras, *cands]}
        own, left_out = [], {}
        for sym in dict.fromkeys([*held, *followed]):
            if sym in have or sym not in known:
                continue
            row = self.bhav.get(sym)
            why = "under ASM/GSM surveillance" if sym in self.surveillance else f"series {row.series} (trade-to-trade)" if row and row.series != "EQ" else ""
            if why and sym not in held:
                left_out[sym] = why
                continue
            own.append({**known[sym], "why": "You hold it" if sym in held else "On your Multibagger list"})
        return own, left_out

    def own_row(self, c: dict, dq: dict, hq: dict, read: dict | None) -> dict:
        """Watched, never a call: the live rules were only tested on index stocks that pass the filters."""
        if dq["status"] == "missing":
            return {"symbol": c["symbol"], "isin": c["isin"], "list": "universe", "checks": [], "reason": "No daily data.", "data": {"1d": dq, "4h": hq}}
        read = {**(read or {"passed": 0, "checks": []}), "list": "universe"}
        if not read["checks"]:
            read["reason"] = f"{c['why']}. The breakout rules cover Nifty 500 stocks only."
        return self.scan_member(c, dq, {}, set(), hq, read)

    def _daily(self, c: dict) -> dict:
        """Daily bars for one candidate; never raises (one bad stock must not stop the run)."""
        try:
            return self.update_daily(c)
        except OutOfTime:
            self.skipped.add(c["symbol"] + ":1d")
            q = self.store.quality(c["isin"], "1d")
            return q or {"status": "missing", "source": "", "last": None, "note": "not loaded yet: out of time, next run"}
        except Exception as e:
            log.exception("daily update failed for %s", c["symbol"])
            return {"status": "missing", "source": "", "last": None, "note": f"error: {e}"}

    def _hourly(self, m: dict, daily_last: str | None) -> dict:
        try:
            return self.update_hourly(m, daily_last)
        except OutOfTime:
            self.skipped.add(m["symbol"] + ":1h")
            stored = self.candles.load(m["isin"], "1h")
            return {"status": "stale" if stored else "missing", "source": "upstox",
                    "last": ist_date(stored[-1].ts).isoformat() if stored else None,
                    "note": "not updated: out of time, next run"}
        except Exception as e:
            log.exception("hourly update failed for %s", m["symbol"])
            return {"status": "missing", "source": "upstox", "last": None, "note": f"error: {e}"}

    def buy_text(self, o: BuyOrder) -> tuple[str, str]:
        """Title and body of a buy alert: how many rupees of stock, how many shares, when, and when not to."""
        day = f"{date.fromisoformat(o.session):%d %b}"
        rules = (f"Buy it at the market open on {day}, then set the stop-loss at ₹{o.stop:,.2f} on Kite. "
                 f"Skip it if it opens at or under ₹{o.stop:,.2f} or above ₹{o.highest:,.2f}. Last close ₹{o.close:,.2f}.")
        if o.shares is None:
            return f"Buy {o.symbol} at the open on {day}", f"{o.why} {rules}"
        return f"Buy {rupees(o.amount)} of {o.symbol} at the open: {o.shares:,} {'share' if o.shares == 1 else 'shares'}", rules

    # ---------- run ----------
    def run(self, refresh_universe: bool = False) -> dict:
        self.bhav = _try(self.src.bhavcopy, self.today, label="bhavcopy", notes=self.notes) or {}
        cands = self.candidates()
        extras = self.extra_candidates(cands)
        self.backfill_from_nse(cands + extras)
        self.update_index()
        dq = dict(zip([c["isin"] for c in cands], self._parallel(self._daily, cands)))
        self._parallel(self._daily, extras)
        uni_state = self.refresh_universe(cands, force=refresh_universe)
        results = _try(self.src.results, {m["symbol"]: m.get("name") or "" for m in uni_state["members"]},
                       label="results_calendar", notes=self.notes)
        fo_ban = _try(self.src.fo_ban, self.today, label="fo_ban", notes=self.notes)
        if fo_ban is None and self.notes["fo_ban"].startswith("not published"):
            fo_ban = set()  # no file = no stocks in ban (holiday / none listed)

        # The session the daily bars end on, not the clock date: a rerun after midnight (or before 6 PM, ahead of the
        # bhavcopy) must not take the next session's date, or that evening's digest would be deduped away.
        as_of = max((q["last"] for q in dq.values() if q.get("last")), default=None) or self.today.isoformat()
        read = self.read_breakouts(cands, extras, uni_state["excluded"], as_of)
        # a stock under this week's filters that passes them tonight and broke out is a buy too, as in the test
        have = {m["symbol"] for m in uni_state["members"]}
        members = uni_state["members"] + [c for c in cands if c["symbol"] not in have and read["rows"].get(c["symbol"], {}).get("list") == "opportunity"]
        own, left_out = self.own_stocks(cands, extras, {m["symbol"] for m in members})
        dq.update({c["isin"]: self.store.quality(c["isin"], "1d") or {"status": "missing"} for c in own if c["isin"] not in dq})
        hqs = dict(zip([m["isin"] for m in members + own],
                       self._parallel(lambda m: self._hourly(m, dq.get(m["isin"], {}).get("last")), members + own)))
        rows: list[dict] = []
        for m in members:
            try:
                rows.append(self.scan_member(m, dq.get(m["isin"], {"status": "missing"}), results, fo_ban, hqs.get(m["isin"], {}), read["rows"].get(m["symbol"])))
            except Exception as e:
                log.exception("scan failed for %s", m["symbol"])
                rows.append({"symbol": m["symbol"], "isin": m["isin"], "list": "universe", "reason": f"Scan error: {e}"})
        for c in own:
            try:
                rows.append(self.own_row(c, dq.get(c["isin"], {"status": "missing"}), hqs.get(c["isin"], {}), read["rows"].get(c["symbol"])))
            except Exception as e:
                log.exception("scan failed for %s", c["symbol"])
                rows.append({"symbol": c["symbol"], "isin": c["isin"], "list": "universe", "reason": f"Scan error: {e}"})
        counts = {k: sum(1 for r in rows if r.get("list") == k) for k in LISTS}
        bad = [r["symbol"] for r in rows if any((q or {}).get("status") != "ok" for q in (r.get("data") or {}).values())]
        issue_notes: dict[str, int] = {}  # why the data is not ok, grouped ("4h stale: 1h bars end #, daily ends #")
        for r in rows:
            for tf, q in (r.get("data") or {}).items():
                if (q or {}).get("status") != "ok":
                    k = re.sub(r"\d[\d-]*", "#", f"{tf} {(q or {}).get('status')}: {(q or {}).get('note') or ''}")[:100]
                    issue_notes[k] = issue_notes.get(k, 0) + 1
        partial = bool(self.skipped)
        if partial:
            self.notes["time_budget"] = f"partial: {len(self.skipped)} download(s) left for the next run"
        reasons: dict[str, int] = {}
        for r in rows:  # why stocks sit in Universe, numbers stripped so similar reasons group together
            if r.get("list") == "universe":
                k = re.sub(r"₹?[\d][\d,.]*(?:–[\d,.]+)?", "#", (r.get("reason") or "no reason").split(":")[0])[:80]
                reasons[k] = reasons.get(k, 0) + 1
        if read["note"]:
            self.notes["live_rules"] = f"no buys tonight: {read['note']}"
        summary = {"partial": partial, "market": read["market"], "rule": breakout.live_rule().key, "counts": counts, "universe_index": settings.universe_index,
                   "universe_reasons": dict(sorted(reasons.items(), key=lambda kv: -kv[1])[:8]), "sources": self.notes, "data_issues": len(bad),
                   "data_issue_notes": dict(sorted(issue_notes.items(), key=lambda kv: -kv[1])[:6]), "members": len(uni_state["members"]), "own": [c["symbol"] for c in own], "left_out": left_out,
                   "excluded": len(uni_state["excluded"]), "universe_refreshed": uni_state["refreshed"],
                   "finished": datetime.now(IST).isoformat(timespec="seconds")}
        self.store.save_scan(as_of, rows, summary)

        buys = [r for r in rows if r.get("buy")]
        for r in buys:
            if self.store.once(f"call#{r['isin']}#{as_of}"):
                b = r["buy"]
                # `t1` only scores the call in the Report (up 2x the risk before the stop); nothing is sold there
                self.store.add_call({"symbol": r["symbol"], "isin": r["isin"], "kind": "entry", "model": breakout.MODEL, "as_of": as_of, "rule": breakout.live_rule().key,
                                     "exit_rule": breakout.live_rule().exit, "entry": b["price"], "stop": b["stop"], "t1": b["t1"], "buy": b, "reason": r["reason"]})
        orders, sized = [], True
        if buys and self.orders:
            try:
                orders = self.orders(rows)
            except Exception:  # the alerts still go out, without a count
                log.exception("sizing failed")
                sized = False
        if buys and not orders:
            why = "Open the app to see how much to buy." if self.orders and not sized else breakout.LOG_IN
            session = breakout.next_session(date.fromisoformat(as_of)).isoformat()
            orders = [BuyOrder(symbol=r["symbol"], rank=r["buy"]["rank"], state="login", why=why, session=session, close=r["buy"]["price"], price=r["buy"]["price"],
                               stop=r["buy"]["stop"], highest=r["buy"]["highest"]) for r in sorted(buys, key=lambda r: r["buy"]["rank"])]
        warn = {r["symbol"]: "".join(f" {b['label']}." for b in r.get("badges", []) if b.get("level") == "warn") for r in rows}
        isin = {r["symbol"]: r.get("isin") for r in rows}
        for o in orders:
            if o.state in ("buy", "login"):
                title, body = self.buy_text(o)
                self.store.add_alert("opportunity", title, body + warn[o.symbol], symbol=o.symbol, dedupe=f"breakout#{isin[o.symbol]}#{as_of}")
        go = [o.symbol + (f" ({rupees(o.amount)}, {o.shares:,} {'share' if o.shares == 1 else 'shares'})" if o.shares else "") for o in orders if o.state in ("buy", "login")]
        left = [f"{o.symbol}: {o.why}" for o in orders if o.state not in ("buy", "login")]
        rising = read["market"]["rising"]
        paused = read["note"] or ("The Nifty 50 is under its 50-day average, so there are no new buys." if rising is False else "")
        self.store.add_alert("digest", f"Evening scan {as_of}: {len(go)} to buy at the next open, {counts['radar']} close to it",
                             " ".join(([f"Buy: {', '.join(go)}."] if go else []) + ([f"Not bought: {' '.join(left)}"] if left else [])
                                      + ([paused] if paused else ["No stock broke out today."] if not buys else [])),
                             dedupe=f"digest#session#{as_of}")
        # Soft sources only feed badges, which already say "not checked": they don't raise a data alert.
        failed = {k: v for k, v in self.notes.items() if k not in SOFT_SOURCES and not v.startswith(("ok", "not published"))}
        if bad or failed:
            self.store.add_alert("data", f"Data issues: {len(bad)} stock(s), {len(failed)} source(s)",
                                 "; ".join(f"{k}: {v}" for k, v in failed.items())
                                 + (f". Stocks: {', '.join(bad[:15])}{' …' if len(bad) > 15 else ''}." if bad else ""),
                                 dedupe=f"data#session#{as_of}")
        return {"as_of": as_of, **summary}
