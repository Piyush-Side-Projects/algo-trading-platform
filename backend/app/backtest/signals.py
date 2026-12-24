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
from app.analysis.structure import analyze_structure, htf_lookup
from app.backtest.rules import RULES, RuleSet, breakout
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
                                                         root / "calls" / "sizing.py", Path(__file__).resolve(),
                                                         root / "backtest" / "rules.py"]
    h = hashlib.sha1(repr(vars(filter_rules())).encode())
    for f in files:
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:10]


def _weeks_to(daily: list[Candle], t: int) -> list[Candle]:
    return weekly(daily[:t + 1])


def _bias_code(s) -> str | None:
    """Why the trend step didn't allow a buy: "down" | "flat" | "range" | "half" | "draw"."""
    return s.bias_missing if s.first_failed == "bias" or s.direction != "bullish" else None


def _call(res) -> tuple[list | None, list | None]:
    """(signal, setup) of one rule set's decision for the evening."""
    if res.seven_stage is None:
        return None, None
    row, order, s = classify(res), buy_order(res), res.seven_stage.current
    setup_day = ist_day(res.candles[s.sweep_index]).isoformat()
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
    passed, bias = s.passed, _bias_code(s)
    if bias:  # a dip in a falling Weekly trend counts as stopped by the trend, whatever a sell setup did with it
        passed, blocked = 0, bias
    if blocked:
        return None, [setup_day, passed, blocked]
    final = s.final if s.final is not None and s.final > order["price"] else s.t1
    if final is None or final <= order["price"]:
        return None, [setup_day, passed, "risk"]
    t1 = s.t1 if s.t1 is not None and order["price"] < s.t1 < final else None
    return [order["action"], order["price"], s.stop, t1, final, setup_day], [setup_day, passed, ""]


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
    for r in (RULES if rules is None else rules) if ok else []:
        sig, setup = _breakout(known, weeks, req) if r.key == "breakout" else _call(base.decide(r.ote, r.tweaks))
        if sig or setup:
            out[r.key] = (sig, setup)
    return out, event, ok


def _breakout(known: list[Candle], weeks: list[Candle], req: AnalysisRequest) -> tuple[list | None, list | None]:
    b = breakout(known)
    if b is None:
        return None, None
    s = req.structure
    h = analyze_structure(weeks, s.resolved_swing_length("1w"), s.choch_to_reverse, s.intermediate_min_candles, s.major_min_candles, req.choch, req.bos)
    day = ist_day(known[-1]).isoformat()
    if htf_lookup(h, weeks, STEP["1w"])(known[-1].ts) == "bearish":
        return None, [day, 0, "down"]
    return ["buy", *b, day], [day, 7, ""]


def blank(symbol: str) -> dict:
    """first = the first stored candle; days / o / h / l / c = the bars from the last KEEP_DAYS, for the replay; thin = the
    days it was under the price or turnover filter. signals / setups are kept per rule set, see `view`."""
    return {"symbol": symbol, "first": None, "days": [], "o": [], "h": [], "l": [], "c": [], "done": [], "thin": [], "events": {},
            "rules": {r.key: {"signals": {}, "setups": {}} for r in RULES}}


def view(entry: dict, rule: str = "now") -> dict:
    """The entry as one rule set sees it: with its `signals` and `setups`. Bundles from before the rule sets only have
    today's rules, at the top level."""
    if "rules" in entry:
        return {**entry, **entry["rules"][rule]}
    return entry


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
        calls, ev, liquid = read_day(entry["symbol"], daily, t, req, base[1] + weekly(daily[base[2]:t + 1]))
        key = d.isoformat()
        if ev:
            entry["events"][key] = ev
        if not liquid:
            entry["thin"].append(key)
        for name, (sig, setup) in calls.items():
            kept = entry["rules"][name]
            if sig:
                kept["signals"][key] = sig
            if setup:
                old = kept["setups"].get(setup[0])
                if old is None or not setup[2] or (old[1] and setup[1] > old[0]):
                    kept["setups"][setup[0]] = setup[1:]
        done.add(key)
    entry["done"] = sorted(done)
    return ok
