"""Market structure engine (video 7).

Rules implemented, all on candle data only:

* Swing high: a candle whose high is above the highs of `swing_length` candles on
  each side. Swing low: the mirror on lows. A swing is only *known* once the
  `swing_length` candles after it have closed, so nothing here looks ahead.
  `strength` counts how many candles on each side it dominates (more = more significant).
* Each swing high is labelled HH / LH (EH if equal) against the previous swing high,
  and each swing low HL / LL (EL) against the previous swing low.
* State starts as ranging. The first time the latest swings read HH + HL it turns
  bullish; LH + LL turns it bearish.
* BOS (continuation): a candle CLOSE beyond the most recent unbroken swing in the
  trend direction (swing high in an uptrend, swing low in a downtrend). A wick does not count.
* CHoCH (warning): a candle close beyond the most recent swing against the trend
  (the last higher low in an uptrend, the last lower high in a downtrend).
  One CHoCH is a warning; `choch_to_reverse` of them in sequence (no BOS in
  between) is a confirmed reversal and flips the trend.
* While ranging, closes beyond swings are not labelled.

External vs internal structure are two runs of the same engine with different
swing sizes. Today both run on the same candles; once the multi-timeframe rules
are decided, the internal layer can be fed lower-timeframe candles instead.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.core.models import Candle

MAX_STRENGTH = 100  # cap for the significance count


class StructureParams(BaseModel):
    swing_length: int = Field(2, ge=1, le=20, description=(
        "External structure: candles on each side a swing high/low must beat (video: at least 2)."))
    internal_swing_length: int = Field(1, ge=1, le=20, description=(
        "Internal structure: smaller swing size for the finer layer used for entry timing."))
    choch_to_reverse: int = Field(2, ge=1, le=5, description=(
        "CHoCHs in a row (no BOS in between) needed to call a confirmed reversal. 1 = flip on the first."))


class Swing(BaseModel):
    index: int
    ts: datetime
    kind: str  # "high" | "low"
    price: float
    label: str | None = None  # HH/LH/EH or HL/LL/EL; None for the first swing of each kind
    confirmed_index: int  # first candle at whose close the swing is known
    strength: int  # candles it dominates on both sides (>= swing_length)


class StructureEvent(BaseModel):
    kind: str  # "BOS" | "CHoCH"
    direction: str  # "bullish" (break up) | "bearish" (break down)
    index: int  # candle whose close broke the level
    ts: datetime
    level: float
    swing_index: int
    swing_ts: datetime
    choch_count: int = 0  # for CHoCH: position in the current sequence (1 = first warning)
    confirmed_reversal: bool = False
    trend_after: str


class StructureResult(BaseModel):
    swing_length: int
    swings: list[Swing]
    events: list[StructureEvent]
    trend: str  # "bullish" | "bearish" | "ranging"
    choch_warnings: int  # CHoCHs in the current unconfirmed sequence
    trend_by_bar: list[str]  # trend after each candle closed


def _strength(candles: list[Candle], i: int, kind: str) -> int:
    val = (lambda c: c.high) if kind == "high" else (lambda c: -c.low)
    v = val(candles[i])
    left = 0
    for j in range(i - 1, max(-1, i - 1 - MAX_STRENGTH), -1):
        if val(candles[j]) >= v:
            break
        left += 1
    right = 0
    for j in range(i + 1, min(len(candles), i + 1 + MAX_STRENGTH)):
        if val(candles[j]) > v:
            break
        right += 1
    return min(left, right)


def find_swings(candles: list[Candle], n: int) -> list[Swing]:
    """Swing points, ordered by index, labelled against the previous swing of the same kind.

    Left side must be strictly lower/higher; right side may tie (so the first candle of
    an equal-high pair is the swing). The last n candles can't hold a swing yet.
    """
    swings: list[Swing] = []
    last: dict[str, float] = {}
    for i in range(n, len(candles) - n):
        c = candles[i]
        left, right = candles[i - n:i], candles[i + 1:i + 1 + n]
        for kind, is_swing in (
            ("high", all(x.high < c.high for x in left) and all(x.high <= c.high for x in right)),
            ("low", all(x.low > c.low for x in left) and all(x.low >= c.low for x in right)),
        ):
            if not is_swing:
                continue
            price = c.high if kind == "high" else c.low
            label = None
            if kind in last:
                prev = last[kind]
                if kind == "high":
                    label = "HH" if price > prev else "LH" if price < prev else "EH"
                else:
                    label = "HL" if price > prev else "LL" if price < prev else "EL"
            last[kind] = price
            swings.append(Swing(index=i, ts=c.ts, kind=kind, price=price, label=label,
                                confirmed_index=i + n, strength=_strength(candles, i, kind)))
    return swings


def analyze_structure(candles: list[Candle], swing_length: int = 2, choch_to_reverse: int = 2) -> StructureResult:
    swings = find_swings(candles, swing_length)
    by_confirm: dict[int, list[Swing]] = {}
    for s in swings:
        by_confirm.setdefault(s.confirmed_index, []).append(s)

    trend = "ranging"
    choch_count = 0
    last_high: Swing | None = None  # most recent known swing high not yet broken by a close
    last_low: Swing | None = None
    latest_label: dict[str, str | None] = {"high": None, "low": None}
    events: list[StructureEvent] = []
    trend_by_bar: list[str] = []

    for t, c in enumerate(candles):
        # 1. Breaks by this candle's close, against swings known before this candle.
        for direction, swing in (("bullish", last_high), ("bearish", last_low)):
            if swing is None:
                continue
            broke = c.close > swing.price if direction == "bullish" else c.close < swing.price
            if not broke:
                continue
            if direction == "bullish":
                last_high = None
            else:
                last_low = None
            if trend == "ranging":
                continue
            if direction == trend:
                kind, choch_count, confirmed = "BOS", 0, False
            else:
                kind = "CHoCH"
                choch_count += 1
                confirmed = choch_count >= choch_to_reverse
            ev = StructureEvent(kind=kind, direction=direction, index=t, ts=c.ts, level=swing.price,
                                swing_index=swing.index, swing_ts=swing.ts,
                                choch_count=choch_count if kind == "CHoCH" else 0,
                                confirmed_reversal=confirmed, trend_after=trend)
            if confirmed:
                trend, choch_count = direction, 0
                ev.trend_after = trend
            events.append(ev)

        # 2. Swings that become known at this close.
        for s in by_confirm.get(t, []):
            if s.kind == "high":
                last_high = s
            else:
                last_low = s
            latest_label[s.kind] = s.label
        if trend == "ranging":
            if latest_label["high"] == "HH" and latest_label["low"] == "HL":
                trend = "bullish"
            elif latest_label["high"] == "LH" and latest_label["low"] == "LL":
                trend = "bearish"
        trend_by_bar.append(trend)

    return StructureResult(swing_length=swing_length, swings=swings, events=events, trend=trend,
                           choch_warnings=choch_count, trend_by_bar=trend_by_bar)


class Alignment(BaseModel):
    index: int
    ts: datetime
    direction: str
    note: str


def internal_realignments(external: StructureResult, internal: StructureResult) -> list[Alignment]:
    """Video 7, step 4: during a pullback the internal layer runs against the external
    trend; the first internal CHoCH back in the external direction marks the realignment."""
    out = []
    for e in internal.events:
        ext = external.trend_by_bar[e.index]
        if e.kind == "CHoCH" and e.choch_count == 1 and e.direction == ext:
            word = "above its lower high" if ext == "bullish" else "below its higher low"
            out.append(Alignment(index=e.index, ts=e.ts, direction=ext,
                                 note=f"Internal structure closed {word}: realigned with the {ext} external trend."))
    return out
