"""Order blocks (video 12).

* Bullish OB: the last bearish candle before a sharp upward displacement.
  Bearish OB: the last bullish candle before a sharp downward displacement.
  The zone is that candle's full high-to-low range.
* Displacement: up to `max_displacement_candles` consecutive candles in the move's
  direction whose net move beyond the OB candle is at least `displacement_ratio`
  average ranges. Without it the candle is not an OB at all (video mistake 1).
* Validity, three criteria (all three by default, `min_criteria`):
  1. displacement with expanding volume (leg volume >= `volume_ratio` x average);
  2. imbalance: the move left a fair value gap (app.analysis.fvg, same size filter);
  3. structural location: the move caused a BOS within `bos_window` candles, or the
     OB sits within `location_tolerance` average ranges of a prior swing low (high),
     or it follows a liquidity sweep within `sweep_window` candles.
* An OB is known once its displacement leg has closed (no look-ahead).
* Mitigation = the first return into the zone. Reaction: wick in and close back out
  on the far side of the zone (or an engulfing candle) = held. A close through the far
  edge (below a bullish OB's low, above a bearish OB's high) = invalidated.
* Interpretation (Location + Structure + Reaction): location = criterion 3,
  structure = the OB's direction agrees with the higher-timeframe trend (or the
  chart's own trend when no HTF is used), reaction = a clean reaction on the first
  touch candle.
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from pydantic import BaseModel, Field

from app.analysis.candles import Pattern, engulfing
from app.analysis.fvg import Fvg, FvgParams, find_fvgs
from app.analysis.liquidity import Sweep
from app.analysis.structure import QualityCheck, StructureEvent, Swing, _avg, alignment, avg_range
from app.core.models import Candle


class OrderBlockParams(BaseModel):
    lookback: int = Field(10, ge=2, le=100, description=(
        "Candles before the OB used for the average range and volume."))
    max_displacement_candles: int = Field(3, ge=1, le=10, description=(
        "Displacement: at most this many consecutive candles in the move's direction."))
    displacement_ratio: float = Field(1.5, ge=0, le=20, description=(
        "Displacement: net move beyond the OB candle of at least this many average ranges."))
    volume_ratio: float = Field(1.2, ge=0, le=10, description=(
        "Criterion 1: average volume of the displacement candles at least this multiple of the recent average."))
    bos_window: int = Field(5, ge=1, le=50, description=(
        "Criterion 3: the move broke structure (BOS) within this many candles after the OB."))
    location_tolerance: float = Field(0.5, ge=0, le=10, description=(
        "Criterion 3: OB low (high) within this many average ranges of a prior swing low (high)."))
    sweep_window: int = Field(3, ge=0, le=20, description=(
        "Criterion 3: a liquidity sweep in the same direction at most this many candles before the OB."))
    min_criteria: int = Field(3, ge=1, le=3, description=(
        "Criteria (of 3) an OB needs to be valid. Below that it is shown as a candidate."))


class OrderBlock(BaseModel):
    id: int
    direction: str  # "bullish" | "bearish"
    index: int  # the OB candle
    ts: datetime
    high: float
    low: float
    displacement_end: int  # last candle of the displacement leg
    known_index: int  # first candle at whose close the OB is known (= displacement_end)
    displacement: float  # net move in average ranges
    checks: list[QualityCheck]
    criteria_met: int
    valid: bool
    location: list[str]  # which structural reasons applied
    fvg: tuple[float, float] | None = None  # (bottom, top) of the first gap the move left
    fvg_ids: list[int] = []  # FVGs in or overlapping the zone (OB + FVG confluence)
    status: str = "untouched"  # "untouched" | "mitigating" | "held" | "invalidated"
    pd_location: str | None = None  # video 24: "discount" | "premium" | "straddles" vs the range when it formed
    pd_weight: str | None = None  # "high" (correct half, range agrees) | "medium" | "low" (wrong half)
    touch_index: int | None = None
    reaction: str | None = None  # "wick_close_away" | "engulfing" | "slow" (closed away on a later candle)
    reaction_index: int | None = None
    invalidated_index: int | None = None
    htf_trend: str | None = None  # at the touch (or now, if untouched)
    htf_alignment: str | None = None
    interpretation: list[QualityCheck] = []  # location, structure, reaction (at mitigation)
    interpretation_score: int | None = None


def analyze_order_blocks(candles: list[Candle], swings: list[Swing], events: list[StructureEvent],
                         sweeps: list[Sweep], trend_by_bar: list[str], p: OrderBlockParams | None = None,
                         htf_trend_at: Callable[[datetime], str | None] | None = None,
                         fvgs: list[Fvg] | None = None) -> list[OrderBlock]:
    """`fvgs` should come from `analyze_fvgs` (same size filter); found with defaults if omitted.
    Links each OB to the FVGs in or overlapping it (OB + FVG confluence, video 13)."""
    p = p or OrderBlockParams()
    if fvgs is None:
        fvgs = find_fvgs(candles, FvgParams())
    obs: list[OrderBlock] = []
    n = len(candles)
    for i in range(1, n - 1):
        ob = candles[i]
        for bullish in (True, False):
            # The OB candle is opposite to the move.
            if bullish and not ob.close < ob.open or not bullish and not ob.close > ob.open:
                continue
            # The next candle must start the move; it is the *last* opposite candle.
            leg_end = None
            for k in range(i + 1, min(n, i + 1 + p.max_displacement_candles)):
                x = candles[k]
                if not (x.close > x.open if bullish else x.close < x.open):
                    break
                leg_end = k
            if leg_end is None:
                continue
            rng = avg_range(candles, i, p.lookback)
            if rng <= 0:
                continue
            move = (candles[leg_end].close - ob.high) if bullish else (ob.low - candles[leg_end].close)
            disp = move / rng
            if disp < p.displacement_ratio:
                continue

            direction = "bullish" if bullish else "bearish"
            vol_avg = _avg([c.volume for c in candles[max(0, i - p.lookback):i]])
            leg_vol = _avg([c.volume for c in candles[i + 1:leg_end + 1]])
            vol_r = leg_vol / vol_avg if vol_avg > 0 else 0.0
            leg_gaps = [g for g in fvgs if g.direction == ("bullish" if bullish else "bearish")
                        and i + 1 <= g.index <= leg_end]
            fvg = (leg_gaps[0].bottom, leg_gaps[0].top) if leg_gaps else None

            reasons = []
            if any(e.kind == "BOS" and e.direction == direction and i < e.index <= i + p.bos_window for e in events):
                reasons.append("move caused a BOS")
            near = [s for s in swings if s.kind == ("low" if bullish else "high") and s.confirmed_index <= i
                    and abs((ob.low if bullish else ob.high) - s.price) <= p.location_tolerance * rng]
            if near or any(s.index == i and s.kind == ("low" if bullish else "high") for s in swings):
                reasons.append("at a prior swing " + ("low" if bullish else "high"))
            if any(sw.direction == direction and i - p.sweep_window <= sw.index <= i for sw in sweeps):
                reasons.append("after a liquidity sweep")

            checks = [
                QualityCheck(name="displacement", passed=vol_r >= p.volume_ratio,
                             detail=f"Move of {disp:.1f} avg ranges in {leg_end - i} candle(s), volume {vol_r:.1f}x average."),
                QualityCheck(name="imbalance", passed=fvg is not None,
                             detail=(f"Left a fair value gap {fvg[0]:.2f}-{fvg[1]:.2f}."
                                     if fvg else "No 3-candle fair value gap in the move.")),
                QualityCheck(name="location", passed=bool(reasons),
                             detail=("; ".join(reasons).capitalize() + ".") if reasons else "Not at a BOS origin, swing point or sweep."),
            ]
            met = sum(1 for c in checks if c.passed)
            obs.append(OrderBlock(
                id=len(obs), direction=direction, index=i, ts=ob.ts, high=ob.high, low=ob.low,
                displacement_end=leg_end, known_index=leg_end, displacement=round(disp, 2), checks=checks,
                criteria_met=met, valid=met >= p.min_criteria, location=reasons, fvg=fvg))
            block = obs[-1]
            # Confluence: the gap this move left, or a nearby same-direction gap overlapping the zone.
            for g in fvgs:
                nearby = abs(g.index - i) <= p.max_displacement_candles + 1
                if g.direction == direction and (g in leg_gaps or (nearby and g.bottom <= block.high and g.top >= block.low)):
                    block.fvg_ids.append(g.id)
                    if g.ob_id is None:
                        g.ob_id = block.id

    for ob in obs:
        _mitigation(ob, candles, trend_by_bar, htf_trend_at)
    return obs


def _mitigation(ob: OrderBlock, candles: list[Candle], trend_by_bar: list[str],
                htf_trend_at: Callable[[datetime], str | None] | None) -> None:
    bull = ob.direction == "bullish"
    for k in range(ob.known_index + 1, len(candles)):
        x = candles[k]
        if ob.status in ("untouched", "mitigating", "held"):
            if (x.close < ob.low) if bull else (x.close > ob.high):  # close through the far edge
                ob.status, ob.invalidated_index = "invalidated", k
                if ob.touch_index is None:
                    ob.touch_index = k
                break
        if ob.status == "untouched":
            if not ((x.low <= ob.high) if bull else (x.high >= ob.low)):
                continue
            ob.touch_index, ob.status = k, "mitigating"
            eng = engulfing(candles[k - 1], x)
            if (x.close > ob.high) if bull else (x.close < ob.low):
                ob.status, ob.reaction, ob.reaction_index = "held", "wick_close_away", k
            elif eng == (Pattern.BULLISH_ENGULFING if bull else Pattern.BEARISH_ENGULFING):
                ob.status, ob.reaction, ob.reaction_index = "held", "engulfing", k
        elif ob.status == "mitigating":
            if (x.close > ob.high) if bull else (x.close < ob.low):
                ob.status, ob.reaction, ob.reaction_index = "held", "slow", k

    at = ob.touch_index if ob.touch_index is not None else len(candles) - 1
    if htf_trend_at is not None:
        ob.htf_trend = htf_trend_at(candles[at].ts)
        ref, src = ob.htf_trend, "higher-timeframe"
    else:
        ref, src = trend_by_bar[at] if trend_by_bar else None, "chart"
    ob.htf_alignment = alignment(ob.direction, ob.htf_trend) if htf_trend_at is not None else None
    if ob.touch_index is None:
        return
    clean = ob.reaction in ("wick_close_away", "engulfing")
    ob.interpretation = [
        QualityCheck(name="location", passed=bool(ob.location),
                     detail=", ".join(ob.location).capitalize() if ob.location else "No structural location."),
        QualityCheck(name="structure", passed=ref == ob.direction,
                     detail=f"The {src} trend was {ref or 'unknown'} at the touch."),
        QualityCheck(name="reaction", passed=clean if ob.status != "mitigating" else None,
                     detail={"wick_close_away": "Wicked into the zone and closed away from it.",
                             "engulfing": "Engulfing candle on the touch.",
                             "slow": "Closed away only on a later candle (not a clean rejection).",
                             None: "Closed through the far edge: invalidated." if ob.status == "invalidated"
                             else "Still inside the zone, no reaction yet."}[ob.reaction]),
    ]
    ob.interpretation_score = sum(1 for c in ob.interpretation if c.passed)
