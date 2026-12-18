"""Candle analyzer (video 4: candle anatomy).

For every candle it measures the body, wicks and range, tags the four core
candle types, answers the four-question checklist, and flags the sequence
("context") rules. The video gives no numbers, so every threshold lives in
`CandleParams` with a standard textbook default and can be changed from the UI.

Pure functions over a list of candles: no data source, broker or I/O here.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field

from app.core.models import Candle


class CandleParams(BaseModel):
    doji_max_body_pct: float = Field(0.10, ge=0, le=0.5, description=(
        "Doji: body is at most this share of the candle's range (0.10 = 10%)."))
    marubozu_min_body_pct: float = Field(0.90, ge=0.5, le=1, description=(
        "Marubozu: body is at least this share of the range, so both wicks together are tiny."))
    hammer_wick_body_ratio: float = Field(2.0, ge=1, le=10, description=(
        "Hammer / inverted hammer: the long wick is at least this many times the body."))
    hammer_max_other_wick_pct: float = Field(0.10, ge=0, le=0.5, description=(
        "Hammer / inverted hammer: the opposite wick is at most this share of the range."))
    lookback: int = Field(10, ge=2, le=100, description=(
        "How many previous candles count as 'recent' for checklist questions 1 and 3."))
    large_body_ratio: float = Field(1.5, ge=1, le=10, description=(
        "Body at least this multiple of the recent average body is called large."))
    small_body_ratio: float = Field(0.5, ge=0, le=1, description=(
        "Body at most this multiple of the recent average body is called small."))
    rejection_wick_pct: float = Field(0.30, ge=0, le=1, description=(
        "A wick of at least this share of the range counts as a clear rejection."))
    momentum_run: int = Field(3, ge=2, le=10, description=(
        "Context rule: this many same-colour candles in a row with growing or shrinking bodies."))
    trend_lookback: int = Field(5, ge=2, le=50, description=(
        "Context rule: candles used to decide that price was in a decline or a rally before a long wick."))
    exhaustion_wick_pct: float = Field(0.50, ge=0, le=1, description=(
        "Context rule: a wick of at least this share of the range after a decline/rally counts as long."))


class Pattern(str, Enum):
    BULLISH_MARUBOZU = "bullish_marubozu"
    BEARISH_MARUBOZU = "bearish_marubozu"
    DOJI = "doji"
    HAMMER = "hammer"
    INVERTED_HAMMER = "inverted_hammer"
    BULLISH_ENGULFING = "bullish_engulfing"
    BEARISH_ENGULFING = "bearish_engulfing"


class ChecklistAnswer(BaseModel):
    question: str
    answer: str
    value: float | None = None  # the number behind the answer, for sorting/filtering


class CandleAnalysis(BaseModel):
    index: int
    ts: datetime
    direction: str  # "bullish" | "bearish" | "neutral"
    body: float
    upper_wick: float
    lower_wick: float
    range: float
    body_pct: float  # shares of the range, 0..1
    upper_wick_pct: float
    lower_wick_pct: float
    close_location: float  # 0 = closed at the low, 1 = closed at the high
    patterns: list[Pattern] = []
    checklist: list[ChecklistAnswer] = []
    context: list[str] = []


QUESTIONS = (
    "Where did it open relative to recent price?",
    "Where did it close relative to its own range?",
    "How large is the body compared to recent candles?",
    "What do the wicks tell you about where price was rejected?",
)


def _r(x: float) -> float:
    return round(x, 4)


def measure(c: Candle) -> dict:
    body = abs(c.close - c.open)
    rng = c.high - c.low
    upper = c.high - max(c.open, c.close)
    lower = min(c.open, c.close) - c.low
    pct = (lambda x: x / rng) if rng > 0 else (lambda x: 0.0)
    direction = "bullish" if c.close > c.open else "bearish" if c.close < c.open else "neutral"
    return dict(body=body, upper_wick=upper, lower_wick=lower, range=rng, direction=direction,
                body_pct=pct(body), upper_wick_pct=pct(upper), lower_wick_pct=pct(lower),
                close_location=(c.close - c.low) / rng if rng > 0 else 0.5)


def single_patterns(m: dict, p: CandleParams) -> list[Pattern]:
    """Marubozu, doji, hammer, inverted hammer. Doji wins over the hammer shapes."""
    if m["range"] <= 0 or m["body_pct"] <= p.doji_max_body_pct:
        return [Pattern.DOJI]
    out: list[Pattern] = []
    if m["body_pct"] >= p.marubozu_min_body_pct:
        out.append(Pattern.BULLISH_MARUBOZU if m["direction"] == "bullish" else Pattern.BEARISH_MARUBOZU)
    body = m["body"]
    if m["lower_wick"] >= p.hammer_wick_body_ratio * body and m["upper_wick_pct"] <= p.hammer_max_other_wick_pct:
        out.append(Pattern.HAMMER)
    elif m["upper_wick"] >= p.hammer_wick_body_ratio * body and m["lower_wick_pct"] <= p.hammer_max_other_wick_pct:
        out.append(Pattern.INVERTED_HAMMER)
    return out


def engulfing(prev: Candle, cur: Candle) -> Pattern | None:
    """Current body fully covers the previous body, in the opposite colour."""
    pb_lo, pb_hi = sorted((prev.open, prev.close))
    cb_lo, cb_hi = sorted((cur.open, cur.close))
    if pb_hi == pb_lo or cb_hi - cb_lo <= pb_hi - pb_lo:
        return None
    if cb_lo > pb_lo or cb_hi < pb_hi:
        return None
    if prev.close < prev.open and cur.close > cur.open:
        return Pattern.BULLISH_ENGULFING
    if prev.close > prev.open and cur.close < cur.open:
        return Pattern.BEARISH_ENGULFING
    return None


def _third(x: float) -> str:
    return "upper third" if x >= 2 / 3 else "lower third" if x <= 1 / 3 else "middle"


def checklist(i: int, candles: list[Candle], ms: list[dict], p: CandleParams) -> list[ChecklistAnswer]:
    c, m = candles[i], ms[i]
    recent = candles[max(0, i - p.lookback):i]

    # 1. Open relative to recent price: gap vs previous close + position in the recent range.
    if recent:
        prev_close = recent[-1].close
        gap = (c.open - prev_close) / prev_close * 100
        hi, lo = max(x.high for x in recent), min(x.low for x in recent)
        pos = (c.open - lo) / (hi - lo) if hi > lo else 0.5
        where = ("above the recent high" if c.open > hi else "below the recent low" if c.open < lo
                 else f"in the {_third(pos)} of the last {len(recent)} candles' range")
        gap_txt = "no gap" if abs(gap) < 0.05 else f"gap {'up' if gap > 0 else 'down'} {abs(gap):.2f}%"
        a1 = ChecklistAnswer(question=QUESTIONS[0], answer=f"Opened {where}, {gap_txt} from the previous close.",
                             value=_r(gap))
    else:
        a1 = ChecklistAnswer(question=QUESTIONS[0], answer="No earlier candles to compare with.")

    # 2. Close relative to its own range.
    cl = m["close_location"]
    who = "buyers" if cl >= 2 / 3 else "sellers" if cl <= 1 / 3 else "neither side"
    a2 = ChecklistAnswer(question=QUESTIONS[1],
                         answer=f"Closed in the {_third(cl)} of its range ({cl:.0%} from the low): {who} held control at the end.",
                         value=_r(cl))

    # 3. Body size vs recent candles.
    bodies = [ms[j]["body"] for j in range(max(0, i - p.lookback), i)]
    avg = sum(bodies) / len(bodies) if bodies else 0
    if avg > 0:
        ratio = m["body"] / avg
        size = ("large (decisive)" if ratio >= p.large_body_ratio
                else "small (contested)" if ratio <= p.small_body_ratio else "average")
        a3 = ChecklistAnswer(question=QUESTIONS[2],
                             answer=f"Body is {ratio:.1f}x the average of the last {len(bodies)} candles: {size}.",
                             value=_r(ratio))
    else:
        a3 = ChecklistAnswer(question=QUESTIONS[2], answer="No earlier candles to compare with.")

    # 4. Wicks: where was price rejected?
    parts = []
    if m["upper_wick_pct"] >= p.rejection_wick_pct:
        parts.append(f"upper wick {m['upper_wick_pct']:.0%} of range: buyers pushed up and were rejected")
    if m["lower_wick_pct"] >= p.rejection_wick_pct:
        parts.append(f"lower wick {m['lower_wick_pct']:.0%} of range: sellers pushed down and were absorbed")
    a4 = ChecklistAnswer(question=QUESTIONS[3],
                         answer=("; ".join(parts).capitalize() + ".") if parts else "No clear rejection: both wicks are short.",
                         value=_r(m["lower_wick_pct"] - m["upper_wick_pct"]))
    return [a1, a2, a3, a4]


def context_notes(i: int, candles: list[Candle], ms: list[dict], p: CandleParams) -> list[str]:
    """Sequence rules from the video, evaluated on the candles ending at index i."""
    notes: list[str] = []
    n = p.momentum_run
    if i + 1 >= n:
        run = ms[i + 1 - n:i + 1]
        dirs = {m["direction"] for m in run}
        if len(dirs) == 1 and (d := dirs.pop()) != "neutral":
            bodies = [m["body"] for m in run]
            side = "buyers" if d == "bullish" else "sellers"
            colour = "green" if d == "bullish" else "red"
            if all(a < b for a, b in zip(bodies, bodies[1:])):
                notes.append(f"{n} {colour} candles with growing bodies: {side} in control with expanding conviction.")
            elif all(a > b for a, b in zip(bodies, bodies[1:])):
                notes.append(f"{n} {colour} candles with shrinking bodies: {side} losing momentum.")
    k = p.trend_lookback
    if i >= k:
        move = candles[i - 1].close - candles[i - k].close
        m = ms[i]
        if move < 0 and m["lower_wick_pct"] >= p.exhaustion_wick_pct:
            notes.append("Long lower wick after a decline: first sign of selling exhaustion, not a reversal by itself.")
        if move > 0 and m["upper_wick_pct"] >= p.exhaustion_wick_pct:
            notes.append("Long upper wick after a rally: first sign of buying exhaustion, not a reversal by itself.")
    return notes


def analyze_candles(candles: list[Candle], params: CandleParams | None = None) -> list[CandleAnalysis]:
    p = params or CandleParams()
    ms = [measure(c) for c in candles]
    out: list[CandleAnalysis] = []
    for i, (c, m) in enumerate(zip(candles, ms)):
        patterns = single_patterns(m, p)
        if i > 0 and (e := engulfing(candles[i - 1], c)):
            patterns.append(e)
        out.append(CandleAnalysis(
            index=i, ts=c.ts, direction=m["direction"],
            body=_r(m["body"]), upper_wick=_r(m["upper_wick"]), lower_wick=_r(m["lower_wick"]), range=_r(m["range"]),
            body_pct=_r(m["body_pct"]), upper_wick_pct=_r(m["upper_wick_pct"]), lower_wick_pct=_r(m["lower_wick_pct"]),
            close_location=_r(m["close_location"]), patterns=patterns,
            checklist=checklist(i, candles, ms, p), context=context_notes(i, candles, ms, p)))
    return out
