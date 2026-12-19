"""Breaker and mitigation blocks (video 26): failed order blocks that flip sides.

When price smashes through an order block with strong candles, the zone changes sides: traders trapped at it
close at breakeven on the return (a short closes by buying), and the side that broke through defends it.

Bullish case (bearish mirrored), built on the existing swings and structure breaks:
1. Trend shift: a bullish BOS or CHoCH closes above a swing high.
2. Look left: the old bearish order block = the last up candle at that swing high (within `look_left` candles
   before it). The zone is that candle's full high-to-low range.
3. Prior sweep: the low between the swing high and the break vs the swing low before the high. A lower low
   (sell-side liquidity taken) = **breaker**; a higher low (no sweep) = **mitigation block**, lower confidence.
4. Displacement: within `displacement_window` candles up to the break, a candle with a range >=
   `displacement_ranges` average ranges and a body >= `displacement_body` of its range, and the break candle
   closes beyond the zone. A slow, wick-heavy drift is kept but marked weak (mistake 2).
5./6. Wait for the pullback: each return to the zone is a touch. The first return is strongest; at
   `depleted_touches` (3) the trapped-trader fuel is spent. A close through the far edge invalidates it.

Entry on a return: a candle in the trade direction that closes back above the zone's middle (the video: closes back
above $64,400 in a $64,200–64,600 breaker). Checks at the entry: zone in discount (premium for shorts) of the live
impulse range (video 24), an inducement swept on the pullback (video 25), the higher timeframe not against.
Stop beyond the full zone and the touch's wick + `stop_buffer_pct` (a liquidity buffer, never inside the zone);
target `target_buffer_pct` short of the nearest untaken opposing liquidity, else the range extreme.
Mitigation blocks need extra confluence and are sized at `mitigation_size` of normal risk.
Analysis only: nothing places an order.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from pydantic import BaseModel, Field

from app.analysis.candles import measure
from app.analysis.liquidity import LiquidityResult
from app.analysis.premium_discount import PdRange, location_at, zone_location
from app.analysis.structure import QualityCheck, StructureResult, avg_range
from app.core.models import Candle


class BreakerParams(BaseModel):
    look_left: int = Field(5, ge=1, le=30, description="Look this many candles left of the broken swing for the old order block candle.")
    displacement_window: int = Field(3, ge=1, le=10, description="Candles up to the break in which a displacement candle must appear.")
    displacement_ranges: float = Field(1.2, ge=0.5, le=5, description="Displacement candle range in average ranges (14).")
    displacement_body: float = Field(0.5, ge=0, le=1, description="Displacement candle body as a share of its range (no wick-heavy drift).")
    depleted_touches: int = Field(3, ge=2, le=10, description="At this many touches the zone is depleted (video: 3-4).")
    stop_buffer_pct: float = Field(0.3, ge=0, le=3, description="Liquidity buffer beyond the zone and wick (video: 63,900 under a 64,200 zone ≈ 0.5%).")
    target_buffer_pct: float = Field(0.15, ge=0, le=5, description="Target this % short of the opposing liquidity (video: 66,900 under 67,000).")
    min_rr: float = Field(3.0, ge=0.5, le=20, description="Risk:reward at or above this is flagged.")
    mitigation_size: float = Field(0.5, ge=0.1, le=1, description="Suggested risk multiplier for a mitigation block (lower confidence).")
    max_entry_touch: int = Field(2, ge=1, le=5, description="Look for entries only on this many first returns.")


class BreakerSetup(BaseModel):
    touch: int  # which return
    touch_index: int
    entry_index: int
    entry_ts: datetime
    entry: float
    stop: float
    target: float | None = None
    target_source: str | None = None
    rr: float | None = None
    meets_rr: bool = False
    location: str | None = None  # discount / premium / straddles vs the live range at entry
    inducement_swept: bool = False
    htf_trend: str | None = None
    checklist: list[QualityCheck] = []
    passed: int = 0
    grade: str = "D"  # A / B / C / D
    verdict: str = "pass"  # "take" | "take, half size" | "pass"
    size_factor: float = 1.0
    outcome: str = "open"
    outcome_index: int | None = None
    result_r: float | None = None
    note: str = ""


class Breaker(BaseModel):
    id: int
    kind: str  # "breaker" | "mitigation"
    direction: str  # trade direction after the flip: "bullish" = old bearish OB now support
    ob_index: int  # the old order block candle
    ob_ts: datetime
    top: float
    bottom: float
    swing_index: int  # the broken swing
    swing_price: float
    prior_index: int  # the swing low (high) before the broken swing
    prior_price: float
    sweep_index: int  # the low (high) between the swing and the break
    sweep_price: float
    break_index: int
    break_kind: str  # "BOS" | "CHoCH"
    known_index: int
    displacement: bool
    displacement_detail: str
    touches: list[int] = []  # candles that started each return
    status: str = "fresh"  # fresh | tested | depleted | invalidated
    invalidated_index: int | None = None
    setups: list[BreakerSetup] = []


class BreakerResult(BaseModel):
    breakers: list[Breaker]
    warnings: list[str] = []


def _disp(candles: list[Candle], b: int, bull: bool, top: float, bottom: float, p: BreakerParams) -> tuple[bool, str]:
    ar = avg_range(candles, b, 14) or 1.0
    best = None
    for k in range(max(0, b - p.displacement_window + 1), b + 1):
        c = candles[k]
        rng = c.high - c.low
        body = abs(c.close - c.open)
        ok_dir = (c.close > c.open) if bull else (c.close < c.open)
        if ok_dir and rng >= p.displacement_ranges * ar and rng > 0 and body / rng >= p.displacement_body:
            best = (k, rng / ar, body / rng)
    beyond = (candles[b].close > top) if bull else (candles[b].close < bottom)
    if best and beyond:
        return True, f"Displacement candle {best[1]:.1f}x average range, body {best[2]:.0%}, close beyond the zone."
    if not beyond:
        return False, "The break candle did not close beyond the zone."
    return False, "Slow or wick-heavy break: no displacement candle (weak)."


def analyze_breakers(candles: list[Candle], ext: StructureResult, liquidity: LiquidityResult, pd_ranges: list[PdRange],
                     inducements: list, htf_trend_at: Callable[[datetime], str | None] | None,
                     interval_minutes: int, p: BreakerParams | None = None, eq_pct: float = 50,
                     ltf_max_minutes: int = 60) -> BreakerResult:
    p = p or BreakerParams()
    n = len(candles)
    out: list[Breaker] = []
    seen: set[int] = set()
    for ev in ext.events:
        if ev.kind not in ("BOS", "CHoCH"):
            continue
        bull = ev.direction == "bullish"
        s_i, b = ev.swing_index, ev.index
        # 2. Look left: last up (down) candle at the broken swing high (low).
        ob = None
        for k in range(s_i, max(-1, s_i - p.look_left - 1), -1):
            c = candles[k]
            if (c.close > c.open) if bull else (c.close < c.open):
                ob = k
                break
        if ob is None or ob in seen:
            continue
        seen.add(ob)
        top, bottom = candles[ob].high, candles[ob].low
        # 3. Prior sweep: the pullback extreme between the swing and the break vs the swing before it.
        kind_prev = "low" if bull else "high"
        prior = [s for s in ext.swings if s.kind == kind_prev and s.index < s_i]
        if not prior or b <= s_i + 1:
            continue
        pr = prior[-1]
        seg = range(s_i + 1, b)
        sw_i = min(seg, key=lambda i: candles[i].low) if bull else max(seg, key=lambda i: candles[i].high)
        sw_p = candles[sw_i].low if bull else candles[sw_i].high
        swept = (sw_p < pr.price) if bull else (sw_p > pr.price)
        disp, why = _disp(candles, b, bull, top, bottom, p)
        br = Breaker(id=len(out) + 1, kind="breaker" if swept else "mitigation", direction=ev.direction, ob_index=ob,
                     ob_ts=candles[ob].ts, top=top, bottom=bottom, swing_index=s_i, swing_price=ev.level,
                     prior_index=pr.index, prior_price=pr.price, sweep_index=sw_i, sweep_price=sw_p, break_index=b,
                     break_kind=ev.kind, known_index=b, displacement=disp, displacement_detail=why)
        # 5./6. Returns to the zone, invalidation, entries.
        inside = False
        for k in range(b + 1, n):
            c = candles[k]
            if (c.close < bottom) if bull else (c.close > top):
                br.status, br.invalidated_index = "invalidated", k
                break
            touching = (c.low <= top) if bull else (c.high >= bottom)
            if touching and not inside:
                br.touches.append(k)
            inside = touching
            if touching and len(br.touches) <= p.max_entry_touch and not any(s.touch == len(br.touches) for s in br.setups):
                mid = (top + bottom) / 2
                m = measure(c)
                if m["direction"] == br.direction and ((c.close >= mid) if bull else (c.close <= mid)):
                    br.setups.append(_setup(br, candles, k, br.touches[-1], len(br.touches), liquidity, pd_ranges, inducements,
                                            htf_trend_at, p, eq_pct))
        if br.status != "invalidated":
            br.status = "depleted" if len(br.touches) >= p.depleted_touches else "tested" if br.touches else "fresh"
        out.append(br)

    warnings: list[str] = []
    live = [x for x in out if x.status not in ("invalidated", "depleted")]
    weak = [x for x in live if not x.displacement]
    if weak:
        warnings.append(f"{len(weak)} live flipped zone(s) broke without displacement: weak, don't call them breakers.")
    if any(x.status == "depleted" for x in out):
        warnings.append("Depleted zones (3+ touches) are shown faded: the trapped-trader fuel is mostly used up.")
    if interval_minutes <= ltf_max_minutes:
        warnings.append("Low timeframe: don't take a bullish breaker here against a strong Daily downtrend (check the higher timeframe).")
    if live and any(x.kind == "mitigation" for x in live):
        warnings.append("Mitigation blocks (no sweep) are weaker than breakers: they need extra confluence and smaller size.")
    warnings.append("Stops go beyond the full zone with a liquidity buffer, never inside it.")
    return BreakerResult(breakers=out, warnings=warnings)


def _setup(br: Breaker, candles: list[Candle], e: int, t: int, touch: int, liquidity: LiquidityResult,
           pd_ranges: list[PdRange], inducements: list, htf_trend_at, p: BreakerParams, eq_pct: float) -> BreakerSetup:
    bull = br.direction == "bullish"
    c = candles[e]
    ext = min(x.low for x in candles[t:e + 1]) if bull else max(x.high for x in candles[t:e + 1])
    edge = min(ext, br.bottom) if bull else max(ext, br.top)
    stop = edge * (1 - p.stop_buffer_pct / 100) if bull else edge * (1 + p.stop_buffer_pct / 100)
    entry = c.close
    risk = abs(entry - stop)
    # Target: nearest untaken opposing pool, a buffer short of it.
    side = "buy_side" if bull else "sell_side"
    best = None
    for pl in liquidity.pools:
        if pl.side != side or pl.status == "merged" or pl.start_index > e or (pl.end_index is not None and pl.end_index <= e):
            continue
        if ((pl.level > entry) if bull else (pl.level < entry)) and (best is None or ((pl.level < best.level) if bull else (pl.level > best.level))):
            best = pl
    rng = location_at(candles, pd_ranges, e, eq_pct)
    if best:
        lvl, src = best.level, f"{'buy' if bull else 'sell'}-side liquidity at {best.level:,.2f}"
    elif rng:
        lvl, src = (rng.high if bull else rng.low), "range extreme"
    else:
        lvl, src = None, None
    tgt = None
    if lvl is not None:
        tgt = lvl * (1 - p.target_buffer_pct / 100) if bull else lvl * (1 + p.target_buffer_pct / 100)
        if (tgt <= entry) if bull else (tgt >= entry):
            tgt = None
    rr = abs(tgt - entry) / risk if tgt and risk > 0 else None
    loc = zone_location(br.direction, br.top, br.bottom, rng)[0] if rng else None
    good = "discount" if bull else "premium"
    idm = any(i.labelled and i.direction == br.direction and i.swept_index is not None and br.break_index < i.swept_index <= e
              and ((i.level > br.top) if bull else (i.level < br.bottom)) for i in inducements)
    ht = htf_trend_at(c.ts) if htf_trend_at else None
    against = ht in ("bullish", "bearish") and ht != br.direction
    react = True
    checks = [
        QualityCheck(name="displacement_break", passed=br.displacement, detail=br.displacement_detail),
        QualityCheck(name="old_ob", passed=True, detail=f"Old {'bearish' if bull else 'bullish'} order block {br.bottom:,.2f}–{br.top:,.2f} at the broken swing."),
        QualityCheck(name="prior_sweep", passed=br.kind == "breaker",
                     detail=(f"{'Lower low' if bull else 'Higher high'} {br.sweep_price:,.2f} swept {br.prior_price:,.2f}: breaker." if br.kind == "breaker"
                             else f"{'Higher low' if bull else 'Lower high'} {br.sweep_price:,.2f}, no sweep: mitigation block.")),
        QualityCheck(name="discount" if bull else "premium", passed=(loc == good) if rng else None,
                     detail=f"Zone in {loc} of the live range." if rng else "No live impulse range."),
        QualityCheck(name="inducement_swept", passed=idm, detail="An inducement was swept on the pullback." if idm else "No inducement swept on the pullback."),
        QualityCheck(name="first_return", passed=touch == 1, detail="First return to the zone." if touch == 1 else f"Return {touch}: weaker."),
        QualityCheck(name="reaction", passed=react, detail=f"{'Bullish' if bull else 'Bearish'} candle closed back {'above' if bull else 'below'} the zone's middle."),
        QualityCheck(name="stop_and_rr", passed=rr is not None and rr >= p.min_rr,
                     detail=(f"Stop {stop:,.2f} beyond the zone + buffer; R:R 1:{rr:.1f}." if rr is not None else "No target level.")),
    ]
    passed = sum(1 for q in checks if q.passed)
    core = br.displacement and (loc == good or not rng) and not against and rr is not None and rr >= p.min_rr
    if br.kind == "mitigation":
        core = core and idm  # extra confluence
    grade = "A" if passed >= 7 else "B" if passed >= 6 else "C" if passed >= 4 else "D"
    if br.kind == "mitigation" and grade in ("A", "B"):
        grade = "B" if grade == "A" else "C"
    verdict = ("take, half size" if br.kind == "mitigation" else "take") if core else "pass"
    s = BreakerSetup(touch=touch, touch_index=t, entry_index=e, entry_ts=c.ts, entry=entry, stop=round(stop, 2),
                     target=round(tgt, 2) if tgt else None, target_source=src if tgt else None,
                     rr=round(rr, 2) if rr is not None else None, meets_rr=rr is not None and rr >= p.min_rr, location=loc,
                     inducement_swept=idm, htf_trend=ht, checklist=checks, passed=passed, grade=grade, verdict=verdict,
                     size_factor=p.mitigation_size if br.kind == "mitigation" else 1.0)
    reasons = []
    if not br.displacement:
        reasons.append("no displacement")
    if rng and loc != good:
        reasons.append(f"zone in {loc}")
    if against:
        reasons.append(f"higher timeframe {ht}")
    if br.kind == "mitigation" and not idm:
        reasons.append("mitigation block without extra confluence")
    if not s.meets_rr:
        reasons.append("R:R below the minimum")
    s.note = (f"{br.kind.capitalize()} return {touch}: {s.verdict}" + (f" ({', '.join(reasons)})" if reasons and s.verdict == "pass" else "") + ".")
    if tgt and risk > 0:
        for j in range(e + 1, len(candles)):
            x = candles[j]
            hs = x.low <= stop if bull else x.high >= stop
            hit = x.high >= tgt if bull else x.low <= tgt
            if hs or hit:
                s.outcome, s.outcome_index, s.result_r = ("stopped", j, -1.0) if hs else ("target", j, s.rr)
                break
    return s


def breaker_example(equity: float = 1_000_000, risk_pct: float = 1.0, max_position_pct: float = 50) -> dict:
    """Video 26's example on an NSE stock (Daily, cash delivery, INR). The video trades Bitcoin on 4H (swing low 62,800
    → high 64,600 → sweep to 62,400 → displacement to 67,000; entry 64,500, stop 63,900, target 66,900 = 4R). The NSE
    version keeps every R: prices = video ÷ 10 − 5,000, so a ₹60 stop on a ₹1,450 stock and 1R fits the position cap.
    Mitigation version: the pullback holds a higher low at ₹1,320 instead of sweeping ₹1,280."""
    entry, stop, target = 1450.0, 1390.0, 1690.0
    one_r = equity * risk_pct / 100
    shares = int(one_r // (entry - stop))
    capped = min(shares, int(equity * max_position_pct / 100 // entry))
    r = round((target - entry) / (entry - stop), 2)
    half = int(one_r * 0.5 // (entry - stop))
    return {
        "market": "NSE stock, Daily candles, cash delivery (long only)",
        "original": {"market": "Bitcoin, 4H, points",
                     "summary": ["Swing low 62,800, swing high 64,600 (bearish OB 64,200–64,600), sweep to 62,400, displacement through the OB to 67,000.",
                                 "Pullback into the old OB (now a breaker), close back above: buy 64,500, stop 63,900, target 66,900 = 4R."]},
        "steps": [
            "The stock makes a low at ₹1,280 and bounces to ₹1,460. The last down candle before the drop (₹1,420–1,460) is a bearish order block.",
            "Price then dips to ₹1,240, under the ₹1,280 low, taking the stops below it (a sweep).",
            "It reverses hard and closes through ₹1,460 to ₹1,700: the old sell zone failed. It is now a breaker, a place to buy.",
            "The leg ₹1,240 → ₹1,700 has its middle at ₹1,470, so the breaker ₹1,420–1,460 is in discount.",
            "On the pullback, a small obvious low at ₹1,540 (bait) gets swept, price enters the breaker and closes back above ₹1,440.",
            "Buy ₹1,450, stop ₹1,390 (below the zone), target ₹1,690, just under the ₹1,700 high: 4R.",
            "If the pullback had instead held a higher low at ₹1,320 (no sweep of ₹1,280), the zone is a mitigation block: same trade, half size.",
        ],
        "sequence": [
            {"step": "Swing low", "price": 1280.0}, {"step": "Swing high (old bearish OB ₹1,420–1,460)", "price": 1460.0},
            {"step": "Sweep below the low (sell-side taken)", "price": 1240.0}, {"step": "Displacement through the OB", "price": 1700.0},
            {"step": "Inducement in premium, swept on the pullback", "price": 1540.0}, {"step": "Reaction: close back above", "price": 1440.0},
        ],
        "range": [1240.0, 1700.0], "equilibrium": 1470.0, "zone": [1420.0, 1460.0],
        "rows": [
            {"case": "Breaker (sweep to ₹1,240 first)", "entry": entry, "stop": stop, "target": target, "r_multiple": r,
             "risk_pct": risk_pct, "shares": shares, "capped_shares": capped, "result_r": r},
            {"case": "Mitigation block (higher low ₹1,320, no sweep)", "entry": entry, "stop": stop, "target": target, "r_multiple": r,
             "risk_pct": risk_pct * 0.5, "shares": half, "capped_shares": min(half, capped), "result_r": round(r * 0.5, 2)},
        ],
        "note": (f"Same zone, same prices. The breaker earns full size: {shares} shares at {risk_pct:g}% risk (₹{shares * entry:,.0f} position). "
                 f"The mitigation block has lower conviction, so half size ({half} shares): +{r * 0.5:g}R of normal risk if it works."),
    }
