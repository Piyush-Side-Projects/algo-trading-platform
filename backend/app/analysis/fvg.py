"""Fair value gaps (video 13).

* Bullish FVG: candle 3's low is above candle 1's high; zone = candle 1 high .. candle 3 low.
  Bearish FVG: candle 3's high is below candle 1's low; zone = candle 3 high .. candle 1 low.
  The gap is known once candle 3 has closed.
* Size filter: gaps smaller than `min_size_ratio` average ranges are dropped (tiny-gap fog).
* Strength, four factors (strong with at least `strong_score` of 4):
  1. displacement: the middle candle's body is at least `displacement_ratio` average ranges;
  2. timeframe: the chart timeframe is at least `min_timeframe_minutes` (default 240 = 4H, so
     4H, Daily and Weekly gaps pass);
  3. structural context: the gap is in the direction of the higher-timeframe trend (the
     chart's own trend when HTF is off) AND the move made a BOS within `bos_window` candles;
  4. freshness: untouched since it formed.
* Mitigation: price enters the zone and rejects it (closes back beyond the near edge, or an
  engulfing candle) = mitigated. Entering and leaving later without that reaction = partially
  mitigated: still live, but no longer fresh (downgraded). A close through the far edge =
  invalidated (the expected interest wasn't there).
"""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from pydantic import BaseModel, Field

from app.analysis.candles import Pattern, engulfing
from app.analysis.structure import QualityCheck, StructureEvent, alignment, avg_range
from app.analysis.volume import VolumeTag
from app.core.models import Candle

INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440, "1w": 10080}


class FvgParams(BaseModel):
    lookback: int = Field(10, ge=2, le=100, description="Candles before the gap used for the average range.")
    min_size_ratio: float = Field(0.3, ge=0, le=10, description=(
        "Size filter: ignore gaps smaller than this many average ranges (avoids tiny-gap fog)."))
    displacement_ratio: float = Field(1.5, ge=0, le=20, description=(
        "Factor 1: the middle candle's body is at least this many average ranges."))
    min_timeframe_minutes: int = Field(240, ge=1, le=100000, description=(
        "Factor 2: the chart timeframe is at least this many minutes (240 = 4H; Daily and Weekly pass)."))
    bos_window: int = Field(3, ge=0, le=50, description=(
        "Factor 3: a BOS in the gap's direction within this many candles of the middle candle."))
    strong_score: int = Field(3, ge=1, le=4, description="Factors (of 4) a gap needs to be called strong.")


class Fvg(BaseModel):
    id: int
    direction: str  # "bullish" | "bearish"
    index: int  # the middle (displacement) candle
    ts: datetime
    start_ts: datetime  # candle 1, where the zone is drawn from
    known_index: int  # candle 3
    bottom: float
    top: float
    size_ratio: float  # gap height in average ranges
    checks: list[QualityCheck] = []
    strength_score: int = 0
    strength: str = "weak"  # "strong" | "weak"
    status: str = "fresh"  # "fresh" | "entered" | "partial" | "mitigated" | "invalidated"
    pd_location: str | None = None  # video 24, see OrderBlock.pd_location
    pd_weight: str | None = None
    touch_index: int | None = None
    depth: float | None = None  # deepest entry into the zone so far, 0 = edge, 1 = far edge
    reaction: str | None = None  # "close_away" | "engulfing"
    reaction_index: int | None = None
    invalidated_index: int | None = None
    htf_trend: str | None = None
    htf_alignment: str | None = None
    ob_id: int | None = None  # order block it overlaps (confluence)
    volume: VolumeTag | None = None  # video 14: displacement volume read


def find_fvgs(candles: list[Candle], p: FvgParams | None = None) -> list[Fvg]:
    p = p or FvgParams()
    out: list[Fvg] = []
    for m in range(1, len(candles) - 1):
        a, b, c = candles[m - 1], candles[m], candles[m + 1]
        for bullish in (True, False):
            if bullish and a.high < c.low:
                bottom, top = a.high, c.low
            elif not bullish and a.low > c.high:
                bottom, top = c.high, a.low
            else:
                continue
            rng = avg_range(candles, m - 1, p.lookback) or (b.high - b.low)
            size = (top - bottom) / rng if rng > 0 else 0.0
            if size < p.min_size_ratio:
                continue
            out.append(Fvg(id=len(out), direction="bullish" if bullish else "bearish", index=m, ts=b.ts,
                           start_ts=a.ts, known_index=m + 1, bottom=bottom, top=top, size_ratio=round(size, 2)))
    return out


def _track(g: Fvg, candles: list[Candle]) -> None:
    bull = g.direction == "bullish"
    height = g.top - g.bottom
    for k in range(g.known_index + 1, len(candles)):
        x = candles[k]
        if (x.close < g.bottom) if bull else (x.close > g.top):  # through the far edge
            g.status, g.invalidated_index = "invalidated", k
            g.touch_index = g.touch_index if g.touch_index is not None else k
            g.depth = 1.0
            return
        if g.status == "mitigated":
            continue
        inside = (x.low <= g.top) if bull else (x.high >= g.bottom)
        if inside:
            d = ((g.top - x.low) if bull else (x.high - g.bottom)) / height if height > 0 else 1.0
            g.depth = round(min(1.0, max(g.depth or 0.0, d)), 3)
            if g.touch_index is None:
                g.touch_index = k
            eng = engulfing(candles[k - 1], x)
            if (x.close > g.top) if bull else (x.close < g.bottom):
                g.status, g.reaction, g.reaction_index = "mitigated", "close_away", k
            elif eng == (Pattern.BULLISH_ENGULFING if bull else Pattern.BEARISH_ENGULFING):
                g.status, g.reaction, g.reaction_index = "mitigated", "engulfing", k
            else:
                g.status = "entered"
        elif g.status == "entered":
            g.status = "partial"  # left the zone without a clear reaction: downgrade


def analyze_fvgs(candles: list[Candle], interval: str, events: list[StructureEvent], trend_by_bar: list[str],
                 p: FvgParams | None = None, htf_trend_at: Callable[[datetime], str | None] | None = None) -> list[Fvg]:
    p = p or FvgParams()
    gaps = find_fvgs(candles, p)
    tf_minutes = INTERVAL_MINUTES.get(interval, 0)
    for g in gaps:
        _track(g, candles)
        b = candles[g.index]
        rng = avg_range(candles, g.index - 1, p.lookback) or (b.high - b.low)
        body_r = abs(b.close - b.open) / rng if rng > 0 else 0.0
        formed = candles[g.known_index].ts
        if htf_trend_at is not None:
            g.htf_trend = htf_trend_at(formed)
            g.htf_alignment = alignment(g.direction, g.htf_trend)
            ref, src = g.htf_trend, "higher-timeframe"
        else:
            ref, src = trend_by_bar[g.known_index] if trend_by_bar else None, "chart"
        bos = any(e.kind == "BOS" and e.direction == g.direction and g.index - 1 <= e.index <= g.index + p.bos_window
                  for e in events)
        g.checks = [
            QualityCheck(name="displacement", passed=body_r >= p.displacement_ratio,
                         detail=f"Middle candle body {body_r:.1f} avg ranges; gap {g.size_ratio:.2f} avg ranges tall."),
            QualityCheck(name="timeframe", passed=tf_minutes >= p.min_timeframe_minutes,
                         detail=f"{interval} chart ({'structural timeframe' if tf_minutes >= p.min_timeframe_minutes else 'lower timeframe, less weight'})."),
            QualityCheck(name="context", passed=ref == g.direction and bos,
                         detail=f"The {src} trend was {ref or 'unknown'}; {'with' if bos else 'no'} BOS in the move."),
            QualityCheck(name="freshness", passed=g.status == "fresh",
                         detail={"fresh": "Untouched since it formed.",
                                 "entered": "Price is inside the gap now.",
                                 "partial": "Entered and left without a clear reaction: downgraded.",
                                 "mitigated": "Entered and rejected (mitigated).",
                                 "invalidated": "Closed through the far edge."}[g.status]),
        ]
        g.strength_score = sum(1 for c in g.checks if c.passed)
        g.strength = "strong" if g.strength_score >= p.strong_score else "weak"
    return gaps
