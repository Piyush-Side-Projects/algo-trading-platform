"""What the app would have said about one stock on each past evening, using only the candles known that evening.

For every day the live rules run on the same window the evening scan uses (the last 250 Daily bars and the Weekly
candles built from them, cut at that day), so later prices can never leak into a decision. Two things are kept:

- `signals[day]`: the buy call for the next session: "buy" (at the open) or "limit" (at the 70.5% line), with its stop,
  T1 and final target. Only calls the scanner would have shown (Opportunity / Radar) and no phase or zone rule blocks.
- `events[day]`: structure that changes an open trade that evening: a bearish CHoCH (exit), a bullish BOS with the
  newest confirmed swing low (trail the stop).
- `setups[sweep day]`: how far each dip below a key level got: the first step it failed, on the evening it got furthest.

This is slow (a few ms to tens of ms per stock per day) but does not depend on the amount, period or index tested, so
the backtest job works it out once, adds one day each evening, and a test only replays the money (simulate.py).
"""
from __future__ import annotations

import hashlib
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from app.analysis.pipeline import AnalysisRequest, build_decision
from app.analysis.resample import IST, STEP, weekly
from app.calls.sizing import buy_order
from app.config import settings
from app.core.models import Candle
from app.scan.scanner import classify
from app.scan.universe import CRORE, FilterRules, avg_turnover

WINDOW = 250  # Daily bars the evening scan reads (app/jobs/evening.py, analyse)
KEEP_DAYS = 760  # calendar days of bars and calls kept (~2 years, as much as the evening job loads)


def ist_day(c: Candle) -> date:
    return c.ts.astimezone(IST).date()


def filter_rules() -> FilterRules:
    return FilterRules(settings.min_turnover_cr, settings.min_price, settings.min_history_days)


@lru_cache
def version() -> str:
    """Changes whenever the code or filters behind a call change, so stored signals are worked out again."""
    root = Path(__file__).resolve().parents[1]
    files = sorted((root / "analysis").glob("*.py")) + [root / "scan" / "scanner.py", root / "scan" / "universe.py",
                                                         root / "calls" / "sizing.py", Path(__file__).resolve()]
    h = hashlib.sha1(repr(vars(filter_rules())).encode())
    for f in files:
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:10]


def _weeks_to(daily: list[Candle], t: int) -> list[Candle]:
    return weekly(daily[:t + 1])


def read_day(symbol: str, daily: list[Candle], t: int, req: AnalysisRequest | None = None,
             weeks: list[Candle] | None = None) -> tuple[list | None, list | None, list | None]:
    """(signal, event, setup) for the evening of bar t. signal = [action, price, stop, t1, final, setup day]; event =
    ["choch"] or ["bos", swing low, its day]; setup = [sweep day, steps passed, what stopped it ("" = a buy call)]."""
    rules = filter_rules()
    known = daily[max(0, t + 1 - WINDOW):t + 1]
    if t + 1 < rules.min_history_days:
        return None, None, None
    tradable = (daily[t].close >= rules.min_price
                and avg_turnover(daily[max(0, t + 1 - rules.turnover_days):t + 1], rules.turnover_days) / CRORE >= rules.min_turnover_cr)
    req = req or AnalysisRequest(symbol=symbol, interval="1d", bars=WINDOW)
    res = build_decision(symbol, "1d", known, req, ("1w", weeks or _weeks_to(daily, t), STEP["1w"]), setups=tradable)
    last = len(known) - 1
    event = None
    today = [e for e in res.external.events if e.index == last]
    if any(e.kind == "CHoCH" and e.direction == "bearish" for e in today):
        event = ["choch"]
    elif any(e.kind == "BOS" and e.direction == "bullish" for e in today):
        lows = [s for s in res.external.swings if s.kind == "low" and s.confirmed_index <= last]
        if lows:
            s = max(lows, key=lambda x: x.confirmed_index)
            event = ["bos", round(s.price, 2), ist_day(known[s.index]).isoformat()]
    if res.seven_stage is None:
        return None, event, None
    row, order, s = classify(res), buy_order(res), res.seven_stage.current
    setup_day = ist_day(known[s.sweep_index]).isoformat()
    if res.zone_read is not None and res.zone_read.hold_buy:
        blocked = "zone"
    elif res.phase.buy_block:
        blocked = "phase"
    elif row["list"] not in ("opportunity", "radar") or order["action"] == "wait":
        blocked = s.first_failed or "late"
    else:
        blocked = ""
    if s.first_failed not in (None, "entry"):  # the 7 steps come first; phase and zone only stop a setup that got there
        blocked = s.first_failed
    setup = [setup_day, s.passed, blocked]
    if blocked:
        return None, event, setup
    final = s.final if s.final is not None and s.final > order["price"] else s.t1
    if final is None or final <= order["price"]:
        return None, event, [setup_day, s.passed, "risk"]
    t1 = s.t1 if s.t1 is not None and order["price"] < s.t1 < final else None
    return [order["action"], order["price"], s.stop, t1, final, setup_day], event, setup


def blank(symbol: str) -> dict:
    """first = the first stored candle; days / o / h / l / c = the bars from the last KEEP_DAYS, for the replay."""
    return {"symbol": symbol, "first": None, "days": [], "o": [], "h": [], "l": [], "c": [], "done": [], "signals": {}, "events": {}, "setups": {}}


def refresh_bars(entry: dict, daily: list[Candle]) -> dict:
    """The stock's entry with today's bars. Worked-out days are kept only if the history they were read from is the
    same: a split refetch or a longer history changes past prices, so everything is worked out again."""
    first = ist_day(daily[0]).isoformat()
    cut = (ist_day(daily[-1]) - timedelta(days=KEEP_DAYS)).isoformat()
    bars = [(d, c) for c in daily if (d := ist_day(c).isoformat()) >= cut]
    now = {d: c.close for d, c in bars}
    old = [(d, x) for d, x in zip(entry["days"], entry["c"]) if d >= cut]
    same = entry["first"] == first and all(now.get(d) == x for d, x in old)
    out = entry if same else blank(entry["symbol"])
    out.update(first=first, days=[d for d, _ in bars], o=[c.open for _, c in bars], h=[c.high for _, c in bars],
               l=[c.low for _, c in bars], c=[c.close for _, c in bars])
    return out


def fill(entry: dict, daily: list[Candle], since: date, stop=lambda: False) -> bool:
    """Work out every missing day from `since` on, newest first. False when `stop()` ended it early."""
    done = set(entry["done"])
    start = max(since.isoformat(), entry["days"][0]) if entry["days"] else since.isoformat()
    todo = [t for t, c in enumerate(daily) if (d := ist_day(c).isoformat()) >= start and d not in done]
    req = AnalysisRequest(symbol=entry["symbol"], interval="1d", bars=WINDOW)
    base: tuple[date | None, list[Candle], int] = (None, [], 0)  # complete weeks before the week being read
    ok = True
    for t in reversed(todo):
        if stop():
            ok = False
            break
        d = ist_day(daily[t])
        monday = d - timedelta(days=d.weekday())
        if base[0] != monday:
            k = t
            while k > 0 and ist_day(daily[k - 1]) >= monday:
                k -= 1
            base = (monday, weekly(daily[:k]), k)
        sig, ev, setup = read_day(entry["symbol"], daily, t, req, base[1] + weekly(daily[base[2]:t + 1]))
        key = d.isoformat()
        if sig:
            entry["signals"][key] = sig
        if ev:
            entry["events"][key] = ev
        if setup:
            old = entry["setups"].get(setup[0])
            if old is None or not setup[2] or (old[1] and setup[1] > old[0]):
                entry["setups"][setup[0]] = setup[1:]
        done.add(key)
    entry["done"] = sorted(done)
    return ok
