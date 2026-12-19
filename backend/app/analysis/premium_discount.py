"""Premium vs discount (video 24): where in the latest impulse leg is price?

1. Draw the range from the most recent impulse leg that broke structure. Uptrend: from the swing low the leg
   started at to the high that leg made (a bullish BOS, or the CHoCH that confirmed a bullish reversal).
   Downtrend: from the swing high down to the low that broke structure. Every new break draws a new range.
2. Equilibrium = 50% of the range. Above it is premium (expensive), below it discount (cheap). Only 0 / 50 / 100.
3. Half-range filter, trend first: in an uptrend only look for buys in discount, in a downtrend only sells in
   premium; otherwise wait. If the main-timeframe trend or the higher timeframe disagrees with the range, wait.

How the leg is found from the existing structure engine (no new swing rules):
- The leg starts at the lowest low (bullish) / highest high (bearish) between the swing that was broken and
  the breaking candle. That is the pullback swing the impulse launched from.
- The leg ends at the highest high (bullish) / lowest low (bearish) from the breaking candle on. It keeps
  extending while price runs, and is fixed once a swing high (low) forms after the break.
- A close beyond the leg's start (below the low of a bullish range) breaks the range: wait for the next break.

Order blocks, supply/demand zones and FVGs get a location tag at the moment they form: a bullish zone in
discount (or a bearish one in premium) of a range pointing the same way is "high" weight, a zone across the
50% line "medium", a zone in the wrong half "low". Analysis only: nothing places an order.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from pydantic import BaseModel, Field

from app.analysis.structure import StructureResult
from app.core.models import Candle


class PdParams(BaseModel):
    equilibrium_pct: float = Field(50, ge=30, le=70, description="Equilibrium as % of the range (video: 50%, the fair-value line).")
    include_reversal: int = Field(1, ge=0, le=1, description="1 = a CHoCH that confirmed a reversal also starts a new range (it broke structure too).")
    wrong_half_reducer: int = Field(1, ge=0, le=1, description="1 = a confluence setup whose zone sits in the wrong half gets a reducer.")
    ltf_max_minutes: int = Field(60, ge=1, le=1440, description="Charts at or below this many minutes are entry timeframes: the range belongs on the main timeframe.")


class PdRange(BaseModel):
    id: str
    direction: str  # "bullish" (low → high) | "bearish" (high → low)
    source: str  # "BOS" | "CHoCH"
    break_index: int  # candle whose close broke structure
    known_index: int  # first candle at whose close the range exists (a CHoCH counts once it has held)
    start_index: int  # the swing the leg launched from
    start: float
    end_index: int  # the leg's extreme so far
    end: float
    end_fixed_index: int | None = None  # candle at which a swing confirmed the leg's end (None = still extending)
    low: float
    high: float
    equilibrium: float
    broken_index: int | None = None  # a close beyond the leg's start
    replaced_index: int | None = None  # known_index of the next range
    status: str = "current"  # "current" | "broken" | "replaced"


class PdCheck(BaseModel):
    question: str
    passed: bool | None  # None = cannot tell yet
    detail: str


class PdState(BaseModel):
    """Where the last close sits, and what the filter says."""
    range_id: str | None = None
    trend: str
    htf_trend: str | None = None
    price: float
    position_pct: float | None = None  # 0 = range low, 100 = range high
    half: str | None = None  # "premium" | "discount" | "equilibrium"
    verdict: str  # "look for buys" | "look for sells" | "wait"
    reason: str
    checklist: list[PdCheck] = []
    warnings: list[str] = []
    candles_since_update: int | None = None


class PdResult(BaseModel):
    ranges: list[PdRange]
    current: PdRange | None = None
    state: PdState
    by_bar: list[str | None] = []  # half of each close vs the range active then (None = no range)


def half_of(price: float, low: float, high: float, eq_pct: float = 50) -> tuple[float, str]:
    pos = (price - low) / (high - low) * 100 if high > low else 50.0
    half = "premium" if pos > eq_pct else "discount" if pos < eq_pct else "equilibrium"
    return round(pos, 1), half


def zone_location(direction: str, top: float, bottom: float, rng: PdRange | None) -> tuple[str | None, str]:
    """(location, weight) of a zone vs a range: location premium / discount / straddles; weight high / medium / low."""
    if rng is None:
        return None, "medium"
    eq = rng.equilibrium
    loc = "discount" if top <= eq else "premium" if bottom >= eq else "straddles"
    good = "discount" if direction == "bullish" else "premium"
    if loc == "straddles":
        return loc, "medium"
    if loc == good and rng.direction == direction:
        return loc, "high"
    return loc, "medium" if loc == good else "low"


def _build(candles: list[Candle], ext: StructureResult, p: PdParams) -> list[PdRange]:
    evs = []
    for ev in ext.events:
        if ev.kind == "BOS":
            evs.append((ev.index, ev))
        elif p.include_reversal and ev.kind == "CHoCH" and ev.confirmed_reversal and ev.counted_index is not None:
            evs.append((ev.counted_index, ev))
    evs.sort(key=lambda x: x[0])
    out: list[PdRange] = []
    n = len(candles)
    for k, ev in evs:
        bull = ev.direction == "bullish"
        lo_i = min(ev.swing_index, ev.index)
        seg = range(lo_i, ev.index + 1)
        s_i = min(seg, key=lambda i: candles[i].low) if bull else max(seg, key=lambda i: candles[i].high)
        start = candles[s_i].low if bull else candles[s_i].high
        # The leg's end: extreme from the break on, fixed by the first swing of that kind confirmed after the break.
        kind = "high" if bull else "low"
        fix = next((s for s in ext.swings if s.kind == kind and s.index >= ev.index), None)
        stop_at = fix.index if fix else n - 1
        span = range(ev.index, stop_at + 1)
        e_i = max(span, key=lambda i: candles[i].high) if bull else min(span, key=lambda i: candles[i].low)
        end = candles[e_i].high if bull else candles[e_i].low
        lo, hi = (start, end) if bull else (end, start)
        out.append(PdRange(id=f"pd-{len(out) + 1}", direction=ev.direction, source=ev.kind, break_index=ev.index,
                           known_index=k, start_index=s_i, start=start, end_index=e_i, end=end,
                           end_fixed_index=fix.confirmed_index if fix else None, low=lo, high=hi,
                           equilibrium=round(lo + (hi - lo) * p.equilibrium_pct / 100, 2)))
    for a, b in zip(out, out[1:]):
        a.replaced_index = b.known_index
    for r in out:
        last = (r.replaced_index or n) - 1
        for i in range(r.known_index + 1, last + 1):
            c = candles[i]
            if (c.close < r.start) if r.direction == "bullish" else (c.close > r.start):
                r.broken_index = i
                break
        r.status = "replaced" if r.replaced_index is not None else "broken" if r.broken_index is not None else "current"
    return out


def range_at(ranges: list[PdRange], t: int, eq_pct: float = 50) -> PdRange | None:
    """The range as it was known at the close of candle t: its end only extends up to t."""
    live = [r for r in ranges if r.known_index <= t]
    if not live:
        return None
    r = live[-1]
    if r.broken_index is not None and r.broken_index <= t:
        return None
    return r


def range_as_of(candles: list[Candle], r: PdRange, t: int, eq_pct: float = 50) -> PdRange:
    """A copy of r with its end limited to candles up to t (no look-ahead while the leg is still running)."""
    if r.end_index <= t:
        return r
    bull = r.direction == "bullish"
    span = range(r.break_index, t + 1)
    e_i = max(span, key=lambda i: candles[i].high) if bull else min(span, key=lambda i: candles[i].low)
    end = candles[e_i].high if bull else candles[e_i].low
    lo, hi = (r.start, end) if bull else (end, r.start)
    return r.model_copy(update={"end_index": e_i, "end": end, "low": lo, "high": hi, "end_fixed_index": None,
                                "equilibrium": round(lo + (hi - lo) * eq_pct / 100, 2)})


def location_at(candles: list[Candle], ranges: list[PdRange], t: int, eq_pct: float = 50) -> PdRange | None:
    r = range_at(ranges, t, eq_pct)
    return range_as_of(candles, r, t, eq_pct) if r else None


def filter_verdict(trend: str, htf: str | None, rng: PdRange | None, half: str | None) -> tuple[str, str]:
    if rng is None:
        return "wait", "No live range: wait for the next break of structure to draw one."
    if trend not in ("bullish", "bearish"):
        return "wait", "Main-timeframe structure is ranging: trend comes first."
    if rng.direction != trend:
        return "wait", f"The range is {rng.direction} but the trend is {trend}: trend comes first."
    if htf in ("bullish", "bearish") and htf != trend:
        return "wait", f"The higher timeframe is {htf}: buying discount against it is catching a falling knife."
    if trend == "bullish":
        return ("look for buys", "Uptrend and price in discount: look for a demand zone / order block and a sweep here."
                ) if half == "discount" else ("wait", f"Uptrend but price is in {half}: wait for the pullback into discount.")
    return ("look for sells", "Downtrend and price in premium: look for a supply zone / order block and a sweep here."
            ) if half == "premium" else ("wait", f"Downtrend but price is in {half}: wait for the rally into premium.")


def analyze_premium_discount(candles: list[Candle], interval_minutes: int, ext: StructureResult, htf_trend: str | None,
                             htf_trend_at: Callable[[datetime], str | None] | None, zones: list, obs: list, sweeps: list,
                             p: PdParams | None = None) -> PdResult:
    p = p or PdParams()
    ranges = _build(candles, ext, p)
    n = len(candles)
    by_bar: list[str | None] = []
    for t in range(n):
        r = location_at(candles, ranges, t, p.equilibrium_pct)
        by_bar.append(half_of(candles[t].close, r.low, r.high, p.equilibrium_pct)[1] if r else None)
    last = candles[-1]
    cur = range_at(ranges, n - 1, p.equilibrium_pct)
    trend = ext.trend
    htf = htf_trend_at(last.ts) if htf_trend_at else htf_trend
    pos = half = None
    if cur:
        pos, half = half_of(last.close, cur.low, cur.high, p.equilibrium_pct)
    verdict, reason = filter_verdict(trend, htf, cur, half)

    # The video's 5-question checklist, as of the last close.
    want = "bullish" if trend == "bullish" else "bearish" if trend == "bearish" else None
    good_half = "discount" if want == "bullish" else "premium" if want == "bearish" else None
    in_half = []
    if cur and want:
        for z in zones:
            if z.direction == want and z.status != "invalidated" and zone_location(want, z.top, z.bottom, cur)[0] == good_half:
                in_half.append(f"{z.kind} {z.bottom:,.2f}–{z.top:,.2f}")
        for o in obs:
            if o.valid and o.direction == want and o.status != "invalidated" and \
                    zone_location(want, o.high, o.low, cur)[0] == good_half:
                in_half.append(f"order block {o.low:,.2f}–{o.high:,.2f}")
    recent = [s for s in sweeps if want and s.direction == want and cur and s.index >= cur.known_index
              and s.status != "broke_through"]
    checks = [
        PdCheck(question="What is the trend on my main timeframe?", passed=want is not None,
                detail=f"{trend.capitalize()}" + (f"; higher timeframe {htf}." if htf else ".")),
        PdCheck(question="Is the range drawn from the most recent impulse that broke structure?", passed=cur is not None,
                detail=(f"{cur.source} {cur.direction} leg {cur.low:,.2f}–{cur.high:,.2f}, drawn automatically on every break."
                        if cur else "No live range (none yet, or the last one was broken).")),
        PdCheck(question="Is price in the correct half?", passed=(half == good_half) if cur and good_half else None,
                detail=f"Price {last.close:,.2f} is at {pos:.0f}% of the range: {half}." if cur else "No range."),
        PdCheck(question="Is there a valid order block or supply/demand zone inside that half?",
                passed=bool(in_half) if cur and good_half else None,
                detail=", ".join(in_half[:3]) if in_half else "None in that half."),
        PdCheck(question="Has nearby liquidity been swept and has price reacted?", passed=bool(recent) if cur and want else None,
                detail=(f"Swept {recent[-1].level:,.2f} ({recent[-1].status})." if recent else "No sweep since the range was drawn.")),
    ]

    warnings: list[str] = []
    if interval_minutes <= p.ltf_max_minutes:
        warnings.append("Mixed timeframes: this is an entry timeframe. Draw the range on your main timeframe (Daily / 4H) "
                        "and use this chart only to refine inside that zone.")
    if cur and htf in ("bullish", "bearish") and htf != cur.direction:
        warnings.append(f"Ignoring the trend: the range is {cur.direction} but the higher timeframe is {htf}.")
    if cur is None and ranges and ranges[-1].broken_index is not None:
        warnings.append(f"Stale range: price closed beyond the start of the last leg ({ranges[-1].start:,.2f}). "
                        "Wait for a new break of structure before using premium / discount.")
    if cur and cur.end_fixed_index is None:
        warnings.append("The leg is still extending: its high/low (and the 50% line) moves until a swing forms.")
    if cur and pos is not None and abs(pos - p.equilibrium_pct) <= 5:
        warnings.append("Price is at equilibrium. 50% is a guide, not a bounce wall: price often goes much deeper "
                        "into discount (premium) before it reacts. Wait for a zone and a reaction.")
    state = PdState(range_id=cur.id if cur else None, trend=trend, htf_trend=htf, price=last.close, position_pct=pos,
                    half=half, verdict=verdict, reason=reason, checklist=checks, warnings=warnings,
                    candles_since_update=(n - 1 - cur.known_index) if cur else None)
    return PdResult(ranges=ranges, current=cur, state=state, by_bar=by_bar)


# ---------- the video's examples, in INR ----------

class LocationRow(BaseModel):
    trader: str
    half: str
    entry: float
    stop: float
    target: float
    risk: float
    reward: float
    r_multiple: float
    position_pct: float
    shares: int


# Worked examples. The video trades Bitcoin on 4H (range 62,000 → 66,000, 600-point stops). The NSE version is the same
# picture on a stock: range ₹1,200 → ₹1,600 on Daily candles, ₹60 stops (prices = video ÷ 10 − 5,000), so every
# R multiple is unchanged and 1R of a ₹10 lakh account fits inside the 50% position cap.
NSE_MARKET = "NSE stock, Daily candles, cash delivery (long only)"
VIDEO_MARKET = "Bitcoin, 4H, points"


def location_comparison(equity: float = 1_000_000, risk_pct: float = 1.0) -> dict:
    """The video's two traders: same range, same risk per share, same target; one buys in premium, one in discount."""
    low, high = 1200.0, 1600.0
    one_r = equity * risk_pct / 100
    rows = []
    for name, entry, stop in (("Trader A (buys in premium)", 1550.0, 1490.0), ("Trader B (buys in discount)", 1340.0, 1280.0)):
        pos, half = half_of(entry, low, high)
        risk, reward = entry - stop, high - entry
        rows.append(LocationRow(trader=name, half=half, entry=entry, stop=stop, target=high, risk=risk, reward=reward,
                                r_multiple=round(reward / risk, 2), position_pct=pos, shares=int(one_r // risk)))
    return {"low": low, "high": high, "equilibrium": (low + high) / 2, "rows": rows, "market": NSE_MARKET,
            "original": {"market": VIDEO_MARKET, "summary": ["Range 62,000 → 66,000, equilibrium 64,000.",
                                                             "Trader A buys 65,500 (premium), stop 64,900: 500 to the high = 0.83R.",
                                                             "Trader B buys 63,400 (discount), stop 62,800: 2,600 to the high = 4.33R."]},
            "steps": ["The stock rallied from ₹1,200 to ₹1,600 and broke structure: that leg is the range. Its middle, ₹1,400, splits it.",
                      "Trader A buys at ₹1,550, near the top (premium). Stop ₹1,490, ₹60 below. Only ₹50 is left to the high: 0.83R.",
                      "Trader B waits for the pullback and buys at ₹1,340, below the middle (discount). Same ₹60 stop. ₹260 to the high: 4.33R.",
                      "Same stock, same stop size, same target: where you buy turns less than 1R into more than 4R."],
            "note": "Same range, same ₹60 risk per share, same target: location alone turns <1R into >4R."}


def location_example(equity: float = 1_000_000, risk_pct: float = 1.0, max_position_pct: float = 50) -> dict:
    """The full example: OB ₹1,300–1,350 in discount, a sweep, entry ₹1,340, stop ₹1,280, target ₹1,580 just below
    buy-side liquidity at ₹1,600 → 4R (video: 63,400 / 62,800 / 65,800 on Bitcoin 4H)."""
    low, high = 1200.0, 1600.0
    eq = (low + high) / 2
    entry, stop, target = 1340.0, 1280.0, 1580.0
    one_r = equity * risk_pct / 100
    shares = int(one_r // (entry - stop))
    capped = min(shares, int(equity * max_position_pct / 100 // entry))
    acct = f"₹{equity / 100_000:g} lakh" if equity >= 100_000 else f"₹{equity:,.0f}"
    steps = [
        {"step": "Range", "detail": f"The stock rallied ₹{low:,.0f} → ₹{high:,.0f} and broke structure. Middle (equilibrium) ₹{eq:,.0f}."},
        {"step": "Discount", "detail": f"Price pulls back below ₹{eq:,.0f}: it is now cheap within the move."},
        {"step": "Order block", "detail": "A bullish order block at ₹1,300–1,350 sits inside discount: a strong place to buy."},
        {"step": "Sweep + reaction", "detail": "Price dips under a small recent low (taking stops) and the candle closes back above it."},
        {"step": "Entry", "detail": f"Buy ₹{entry:,.0f}, stop ₹{stop:,.0f} below the order block and the sweep (₹{entry - stop:,.0f} a share), "
                                    f"target ₹{target:,.0f}, just under the old high at ₹{high:,.0f} where buy stops sit."},
        {"step": "Size", "detail": f"{acct} account, {risk_pct:g}% = ₹{one_r:,.0f} risk → {shares} shares "
                                   f"(₹{shares * entry:,.0f} position)."},
        {"step": "Result", "detail": f"Target hit: +{(target - entry) / (entry - stop):g}R = ₹{shares * (target - entry):,.0f}. Stopped: -1R = ₹{shares * (entry - stop):,.0f}."},
    ]
    if capped < shares:
        steps.append({"step": "Position cap", "detail": f"Delivery pays in full: the {max_position_pct:g}% max position allows {capped} shares "
                                                        f"(₹{capped * entry:,.0f}), risking ₹{capped * (entry - stop):,.0f} = "
                                                        f"{capped * (entry - stop) / one_r:.2f}R."})
    return {"low": low, "high": high, "equilibrium": eq, "order_block": [1300.0, 1350.0], "entry": entry, "stop": stop,
            "target": target, "r_multiple": round((target - entry) / (entry - stop), 2), "shares": shares, "capped_shares": capped,
            "risk": shares * (entry - stop), "reward": shares * (target - entry), "position_pct": half_of(entry, low, high)[0],
            "steps": steps, "market": NSE_MARKET,
            "original": {"market": VIDEO_MARKET, "summary": ["Range 62,000 → 66,000; bullish order block 63,000–63,500 in discount.",
                                                             "Sweep of an internal low, close back above.",
                                                             "Buy 63,400, stop 62,800, target 65,800 below 66,000 = 4R."]},
            "bearish": "For a short, invert it: draw high to low, wait for a rally into premium, a bearish order block or "
                       "supply zone and a sweep of a high, stop above them, target sell-side liquidity at the prior low."}
