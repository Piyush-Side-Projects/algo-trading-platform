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
  between) is a confirmed reversal and flips the trend. A CHoCH only counts once it
  has held beyond its level for `snapback_candles` closes; one that closes back
  inside first is a liquidity sweep and is not counted (Piyush's call, 2026-12-19).
* While ranging, closes beyond swings are not labelled.

Swing significance (video 8): `strength` is how many candles a swing holds on each
side. Minor < 3 <= intermediate < 5 <= major by default (both cut-offs editable).
Strength keeps growing while later candles stay below/above the swing, so a recent
swing can be promoted as more candles close. Each swing also carries the size of the
move into it and how far it cleared the previous swing of the same kind; the spacing
of the last three highs/lows tells widening (momentum) from shrinking (tiring).
The default swing size follows the timeframe: 3 candles each side on Daily, 2 on 4H and below.

External vs internal structure are two runs of the same engine with different
swing sizes. Today both run on the same candles; once the multi-timeframe rules
are decided, the internal layer can be fed lower-timeframe candles instead.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.analysis.volume import VolumeTag
from app.core.models import Candle

MAX_STRENGTH = 100  # cap for the significance count


# Video 8: minimum candles each side by timeframe (4H: 2, Daily: 3). Intraday below 4H isn't
# covered by the video, so it uses the 4H value.
SWING_LENGTH_BY_INTERVAL = {"1d": 3, "4h": 2, "1h": 2, "15m": 2, "5m": 2, "1m": 2}


def default_swing_length(interval: str) -> int:
    return SWING_LENGTH_BY_INTERVAL.get(interval, 2)


class StructureParams(BaseModel):
    swing_length: int = Field(0, ge=0, le=20, description=(
        "External structure: candles on each side a swing high/low must beat. "
        "0 = by timeframe (video 8: 3 on Daily, 2 on 4H and below)."))
    internal_swing_length: int = Field(1, ge=1, le=20, description=(
        "Internal structure: smaller swing size for the finer layer used for entry timing."))
    choch_to_reverse: int = Field(2, ge=1, le=5, description=(
        "CHoCHs in a row (no BOS in between) needed to call a confirmed reversal. 1 = flip on the first."))
    intermediate_min_candles: int = Field(3, ge=2, le=50, description=(
        "Significance: a swing holding at least this many candles each side is intermediate (below = minor)."))
    major_min_candles: int = Field(5, ge=3, le=100, description=(
        "Significance: a swing holding at least this many candles each side is major."))

    def resolved_swing_length(self, interval: str) -> int:
        return self.swing_length or default_swing_length(interval)


class ChochParams(BaseModel):
    """Video 9. The video gives no numbers; these are adjustable starting points."""
    lookback: int = Field(10, ge=2, le=100, description=(
        "Candles before the break used for the average range, body and volume."))
    min_body_pct: float = Field(0.6, ge=0, le=1, description=(
        "Strong break candle: body is at least this share of its range (full-bodied)."))
    beyond_ratio: float = Field(0.25, ge=0, le=5, description=(
        "Strong break candle: closes beyond the level by at least this many average ranges ('well beyond')."))
    volume_ratio: float = Field(1.2, ge=0, le=10, description=(
        "Strong: break candle volume is at least this multiple of the recent average volume."))
    mature_bos: int = Field(2, ge=0, le=20, description=(
        "Strong: the trend being broken had at least this many BOS (a mature trend)."))
    snapback_candles: int = Field(3, ge=1, le=10, description=(
        "Weak / likely sweep: a close back inside the level within this many candles after the break."))
    strong_score: int = Field(3, ge=1, le=4, description=(
        "Checks (of 4: candle, volume, maturity, held beyond) a CHoCH needs to be called strong."))
    retest_tolerance: float = Field(0.25, ge=0, le=5, description=(
        "Pullback / retest: price within this many average ranges of the level counts as a test."))


class BosParams(BaseModel):
    """Video 10. Break candle and volume checks reuse the CHoCH settings (lookback, body, beyond, volume)."""
    clean_efficiency: float = Field(0.5, ge=0, le=1, description=(
        "Clean pullback: net move / total close-to-close travel of the pullback leg is at least this (1 = straight line)."))
    max_linger: int = Field(5, ge=0, le=50, description=(
        "Clean pullback: at most this many candles spent at the pullback low/high before the break (no long grind)."))
    strong_score: int = Field(2, ge=1, le=3, description=(
        "Checks (of 3: break candle, volume, clean pullback) a BOS needs to be called strong."))


def significance(strength: int, intermediate: int = 3, major: int = 5) -> str:
    return "major" if strength >= major else "intermediate" if strength >= intermediate else "minor"


class Swing(BaseModel):
    index: int
    ts: datetime
    kind: str  # "high" | "low"
    price: float
    label: str | None = None  # HH/LH/EH or HL/LL/EL; None for the first swing of each kind
    confirmed_index: int  # first candle at whose close the swing is known
    strength: int  # candles it holds on both sides (>= swing_length); more = more significant
    level: str  # "minor" | "intermediate" | "major", from strength
    move: float  # size of the move into the swing: from the opposite extreme since the previous opposite swing
    move_pct: float  # move as % of that starting price
    clearance: float | None = None  # price minus the previous swing of the same kind (how far it cleared it)


class QualityCheck(BaseModel):
    name: str  # "break_candle" | "volume" | "trend_maturity" | "held_beyond"
    passed: bool | None  # None = not decided yet (held_beyond while the snap-back window is open)
    detail: str


class StructureEvent(BaseModel):
    kind: str  # "BOS" | "CHoCH"
    direction: str  # "bullish" (break up) | "bearish" (break down)
    index: int  # candle whose close broke the level
    ts: datetime
    level: float
    swing_index: int
    swing_ts: datetime
    choch_count: int = 0  # for CHoCH: position in the reversal count once it has held (0 = not counted)
    counted_index: int | None = None  # candle at which the CHoCH had held long enough to count
    confirmed_reversal: bool = False  # this CHoCH completed the count and flipped the trend (at counted_index)
    trend_after: str
    trend_bos_count: int = 0  # BOS in the current trend before this event (trend maturity)
    # ---- CHoCH only (video 9). These look at candles after the break, so they update as candles close.
    strength: str | None = None  # "strong" | "weak" | "sweep" (snapped back) | "pending"
    strength_score: int | None = None
    checks: list[QualityCheck] = []
    confirmation: str | None = None  # "awaiting" | "swing_formed" | "retest_held" | "confirmed" | "failed"
    opposing_swing_index: int | None = None  # the lower high / higher low that formed after the break
    retest_index: int | None = None  # candle that revisited the level and failed to reclaim it
    confirmed_index: int | None = None
    failed_index: int | None = None  # candle that closed back beyond the level (reclaimed it)
    # ---- BOS only (video 10). retest_index / failed_index above are shared.
    retest_status: str | None = None  # "awaiting" | "retest_held" | "failed" | "no_retest"
    # ---- Higher-timeframe alignment (both kinds), filled in by the API when an HTF is used.
    htf_trend: str | None = None
    htf_alignment: str | None = None  # "aligned" | "against" | "htf_ranging"
    volume: VolumeTag | None = None  # video 14: confirms / questions / neutral


class Pullback(BaseModel):
    """Video 9: price tests the last HL (uptrend) / LH (downtrend) but closes on the trend side."""
    index: int
    ts: datetime
    trend: str
    level: float
    swing_index: int
    wick_through: bool  # the wick went past the level but the close held


class StructureResult(BaseModel):
    swing_length: int
    swings: list[Swing]
    events: list[StructureEvent]
    trend: str  # "bullish" | "bearish" | "ranging"
    choch_warnings: int  # CHoCHs in the current unconfirmed sequence
    trend_by_bar: list[str]  # trend after each candle closed
    spacing_highs: str  # "widening" | "shrinking" | "steady" | "n/a": gaps between the last 3 swing highs
    spacing_lows: str
    spacing_note: str
    pullbacks: list[Pullback] = []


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


def find_swings(candles: list[Candle], n: int, intermediate: int = 3, major: int = 5) -> list[Swing]:
    """Swing points, ordered by index, labelled against the previous swing of the same kind.

    Left side must be strictly lower/higher; right side may tie (so the first candle of
    an equal-high pair is the swing). The last n candles can't hold a swing yet.
    """
    swings: list[Swing] = []
    last: dict[str, float] = {}
    last_idx: dict[str, int] = {}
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
            clearance = round(price - last[kind], 4) if kind in last else None
            last[kind] = price
            strength = _strength(candles, i, kind)
            # Move into the swing: from the opposite extreme since the previous opposite swing
            # (or since the start of the candles it holds on its left, if there is none yet).
            other = "low" if kind == "high" else "high"
            start = last_idx.get(other, max(0, i - strength))
            seg = candles[start:i + 1]
            origin = min(x.low for x in seg) if kind == "high" else max(x.high for x in seg)
            move = abs(price - origin)
            last_idx[kind] = i
            swings.append(Swing(index=i, ts=c.ts, kind=kind, price=price, label=label, confirmed_index=i + n,
                                strength=strength, level=significance(strength, intermediate, major),
                                move=round(move, 4), move_pct=round(move / origin * 100, 3) if origin else 0.0,
                                clearance=clearance))
    return swings


def spacing(swings: list[Swing], kind: str) -> str:
    """Video 8: widening gaps between successive swing highs (or lows) = building momentum,
    shrinking gaps = the side in control is tiring. Uses the last three swings of that kind."""
    prices = [s.price for s in swings if s.kind == kind][-3:]
    if len(prices) < 3:
        return "n/a"
    d1, d2 = prices[1] - prices[0], prices[2] - prices[1]
    if d1 == 0 or d2 == 0 or (d1 > 0) != (d2 > 0):
        return "n/a"  # not a clean HH-HH or LL-LL run
    return "widening" if abs(d2) > abs(d1) else "shrinking" if abs(d2) < abs(d1) else "steady"


def _spacing_note(trend: str, highs: str, lows: str) -> str:
    if trend == "bullish":
        lead, side = highs, "buyers"
    elif trend == "bearish":
        lead, side = lows, "sellers"
    else:
        return "Ranging: spacing only matters inside a trend."
    if lead == "widening":
        return f"Each new {'high' if trend == 'bullish' else 'low'} clears the last by more: {side} building momentum."
    if lead == "shrinking":
        return f"Each new {'high' if trend == 'bullish' else 'low'} barely clears the last: {side} tiring, watch for a CHoCH."
    return "Not enough clean swings in the trend direction to read spacing."


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def avg_range(candles: list[Candle], t: int, lookback: int) -> float:
    """Average high-low range of the `lookback` candles before index t."""
    return _avg([c.high - c.low for c in candles[max(0, t - lookback):t]])


def analyze_structure(candles: list[Candle], swing_length: int = 2, choch_to_reverse: int = 2,
                      intermediate_min_candles: int = 3, major_min_candles: int = 5,
                      choch: ChochParams | None = None, bos: BosParams | None = None) -> StructureResult:
    cp = choch or ChochParams()
    bp = bos or BosParams()
    swings = find_swings(candles, swing_length, intermediate_min_candles, major_min_candles)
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
    pullbacks: list[Pullback] = []
    tested: set[int] = set()  # swings already reported as a held pullback
    bos_in_trend = 0

    pending: list[StructureEvent] = []  # CHoCHs still inside their snap-back window
    window = cp.snapback_candles

    for t, c in enumerate(candles):
        # 0. A CHoCH counts toward the reversal only once it has held beyond its level for
        #    `snapback_candles` closes; a close back inside first makes it a sweep (not counted).
        for ev in list(pending):
            back = c.close >= ev.level if ev.direction == "bearish" else c.close <= ev.level
            if back:
                pending.remove(ev)
            elif t == ev.index + window:
                pending.remove(ev)
                if trend == "ranging" or ev.direction == trend:
                    continue  # the trend already turned this way
                choch_count += 1
                ev.choch_count, ev.counted_index = choch_count, t
                if choch_count >= choch_to_reverse:
                    trend, choch_count, bos_in_trend = ev.direction, 0, 0
                    ev.confirmed_reversal = True
                ev.trend_after = trend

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
            kind = "BOS" if direction == trend else "CHoCH"
            if kind == "BOS":
                choch_count = 0
                bos_in_trend += 1
            ev = StructureEvent(kind=kind, direction=direction, index=t, ts=c.ts, level=swing.price,
                                swing_index=swing.index, swing_ts=swing.ts, trend_after=trend,
                                trend_bos_count=bos_in_trend - (1 if kind == "BOS" else 0))
            if kind == "CHoCH":
                pending.append(ev)
            events.append(ev)

        # Normal pullback: tests the swing that a CHoCH would break, but the close holds.
        guard = last_low if trend == "bullish" else last_high if trend == "bearish" else None
        if guard is not None and guard.index not in tested:
            tol = cp.retest_tolerance * avg_range(candles, t, cp.lookback)
            if trend == "bullish" and c.low <= guard.price + tol and c.close >= guard.price:
                hit = c.low < guard.price
            elif trend == "bearish" and c.high >= guard.price - tol and c.close <= guard.price:
                hit = c.high > guard.price
            else:
                hit = None
            if hit is not None:
                tested.add(guard.index)
                pullbacks.append(Pullback(index=t, ts=c.ts, trend=trend, level=guard.price,
                                          swing_index=guard.index, wick_through=hit))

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
            if trend != "ranging":
                bos_in_trend = 0
        trend_by_bar.append(trend)

    for i, ev in enumerate(events):
        if ev.kind == "CHoCH":
            assess_choch(ev, candles, swings, cp)
        else:
            nxt = next((e.index for e in events[i + 1:] if e.kind == "BOS" and e.direction == ev.direction), None)
            assess_bos(ev, candles, cp, bp, nxt)
    sh, sl = spacing(swings, "high"), spacing(swings, "low")
    return StructureResult(swing_length=swing_length, swings=swings, events=events, trend=trend,
                           choch_warnings=choch_count, trend_by_bar=trend_by_bar,
                           spacing_highs=sh, spacing_lows=sl, spacing_note=_spacing_note(trend, sh, sl),
                           pullbacks=pullbacks)


def break_checks(ev: StructureEvent, candles: list[Candle], p: ChochParams) -> list[QualityCheck]:
    """Checks shared by BOS (video 10) and CHoCH (video 9): break candle and volume."""
    t, level, c = ev.index, ev.level, candles[ev.index]
    rng_avg = avg_range(candles, t, p.lookback)
    vol_avg = _avg([x.volume for x in candles[max(0, t - p.lookback):t]])
    rng = c.high - c.low
    body_pct = abs(c.close - c.open) / rng if rng > 0 else 0.0
    beyond = (level - c.close) if ev.direction == "bearish" else (c.close - level)
    beyond_r = beyond / rng_avg if rng_avg > 0 else 0.0
    vol_r = c.volume / vol_avg if vol_avg > 0 else 0.0
    return [
        QualityCheck(name="break_candle", passed=body_pct >= p.min_body_pct and beyond_r >= p.beyond_ratio,
                     detail=f"Body {body_pct:.0%} of range, closed {beyond_r:.2f} avg ranges beyond the level."),
        QualityCheck(name="volume", passed=vol_r >= p.volume_ratio,
                     detail=f"Volume {vol_r:.1f}x the {p.lookback}-candle average."),
    ]


def assess_bos(ev: StructureEvent, candles: list[Candle], p: ChochParams, bp: "BosParams",
               next_same: int | None) -> None:
    """Video 10: strong vs weak BOS, then the retest entry status.

    Written for a bullish BOS (a swing high closed through); a bearish BOS is the mirror.
    `next_same` is the index of the next BOS in the same direction, if any.
    """
    t, level = ev.index, ev.level
    bull = ev.direction == "bullish"
    # Preceding pullback: from the broken swing to the extreme before the break.
    start = ev.swing_index + 1 if t > ev.swing_index + 1 else ev.swing_index
    leg = candles[start:t]
    ext_i = start + (min(range(len(leg)), key=lambda k: leg[k].low) if bull
                     else max(range(len(leg)), key=lambda k: leg[k].high))
    pull = candles[ev.swing_index:ext_i + 1]
    path = sum(abs(b.close - a.close) for a, b in zip(pull, pull[1:]))
    eff = abs(pull[-1].close - pull[0].close) / path if path > 0 else 1.0
    linger = t - ext_i - 1  # candles spent after the pullback extreme before the break
    clean = eff >= bp.clean_efficiency and linger <= bp.max_linger
    checks = break_checks(ev, candles, p) + [QualityCheck(
        name="clean_pullback", passed=clean,
        detail=(f"Pullback of {len(pull) - 1} candle(s) with efficiency {eff:.2f} "
                f"(1 = straight line), then {linger} candle(s) at the low before the break."
                if bull else
                f"Pullback of {len(pull) - 1} candle(s) with efficiency {eff:.2f} "
                f"(1 = straight line), then {linger} candle(s) at the high before the break."))]
    ev.checks = checks
    ev.strength_score = sum(1 for k in checks if k.passed)
    ev.strength = "strong" if ev.strength_score >= bp.strong_score else "weak"

    # Retest entry: price leaves the level, comes back to it and closes on the right side.
    tol = p.retest_tolerance * avg_range(candles, t, p.lookback)
    moved_away = False
    status = "awaiting"
    for k in range(t + 1, len(candles)):
        x = candles[k]
        if (x.close < level) if bull else (x.close > level):
            ev.failed_index, status = k, "failed"
            break
        if next_same is not None and k >= next_same:
            status = "no_retest"
            break
        near = x.low <= level + tol if bull else x.high >= level - tol
        if moved_away and near:
            ev.retest_index, status = k, "retest_held"
            break
        moved_away = moved_away or not near
    ev.retest_status = status


def assess_choch(ev: StructureEvent, candles: list[Candle], swings: list[Swing], p: ChochParams) -> None:
    """Video 9: strong vs weak, then the two-step confirmation (new opposing swing, retest and hold).

    Directions below are written for a bearish CHoCH (an uptrend's higher low broken);
    a bullish CHoCH is the mirror image.
    """
    t, level = ev.index, ev.level
    bear = ev.direction == "bearish"
    rng_avg = avg_range(candles, t, p.lookback)
    inside = (lambda x: x.close >= level) if bear else (lambda x: x.close <= level)  # back inside the old structure

    after = candles[t + 1:t + 1 + p.snapback_candles]
    snap = next((t + 1 + k for k, x in enumerate(after) if inside(x)), None)
    held: bool | None = False if snap is not None else (True if len(after) == p.snapback_candles else None)

    checks = break_checks(ev, candles, p) + [
        QualityCheck(name="trend_maturity", passed=ev.trend_bos_count >= p.mature_bos,
                     detail=f"The trend had {ev.trend_bos_count} BOS before this break."),
        QualityCheck(name="held_beyond", passed=held, detail=(
            f"Closed back inside {snap - t} candle(s) later: likely a liquidity sweep." if snap is not None
            else f"Stayed beyond the level for {p.snapback_candles} candles." if held
            else f"Waiting for {p.snapback_candles - len(after)} more candle(s).")),
    ]
    ev.checks = checks
    ev.strength_score = sum(1 for k in checks if k.passed)
    ev.strength = ("sweep" if held is False else "pending" if held is None
                   else "strong" if ev.strength_score >= p.strong_score else "weak")

    # Two-step confirmation.
    prior = [s for s in swings if s.kind == ("high" if bear else "low") and s.index < t]
    ref = prior[-1].price if prior else None  # the high (low) before the break
    tol = p.retest_tolerance * rng_avg
    swing_at = retest_at = None
    moved_away = False  # a retest needs price to leave the level first, then come back to it
    status = "awaiting"
    for k in range(t + 1, len(candles)):
        x = candles[k]
        if inside(x):
            ev.failed_index, status = k, "failed"
            break
        if swing_at is None:
            new = next((s for s in swings if s.kind == ("high" if bear else "low") and s.index > t
                        and s.confirmed_index == k and ref is not None
                        and (s.price < ref if bear else s.price > ref)), None)
            if new:
                swing_at, ev.opposing_swing_index = k, new.index
        near = x.high >= level - tol if bear else x.low <= level + tol
        if retest_at is None and moved_away and near:
            retest_at = ev.retest_index = k
        moved_away = moved_away or not near
        if swing_at is not None and retest_at is not None:
            ev.confirmed_index, status = k, "confirmed"
            break
        status = "swing_formed" if swing_at is not None else "retest_held" if retest_at is not None else "awaiting"
    ev.confirmation = status


class Alignment(BaseModel):
    index: int
    ts: datetime
    direction: str
    note: str


def internal_realignments(external: StructureResult, internal: StructureResult) -> list[Alignment]:
    """Video 7, step 4: during a pullback the internal layer runs against the external
    trend; the first internal CHoCH back in the external direction marks the realignment."""
    out = []
    prev: StructureEvent | None = None
    for e in internal.events:
        ext = external.trend_by_bar[e.index]
        first = not (prev and prev.kind == "CHoCH" and prev.direction == e.direction)
        if e.kind == "CHoCH" and first and e.direction == ext:
            word = "above its lower high" if ext == "bullish" else "below its higher low"
            out.append(Alignment(index=e.index, ts=e.ts, direction=ext,
                                 note=f"Internal structure closed {word}: realigned with the {ext} external trend."))
        prev = e
    return out


def htf_lookup(htf: StructureResult, htf_candles: list[Candle], htf_step):
    """Return f(ts) -> HTF trend as of the last HTF candle that had closed by `ts` (or None)."""
    import bisect
    closes = [c.ts + htf_step for c in htf_candles]

    def trend_at(ts: datetime) -> str | None:
        j = bisect.bisect_right(closes, ts) - 1
        return htf.trend_by_bar[j] if j >= 0 else None
    return trend_at


def alignment(direction: str, htf_trend: str | None) -> str | None:
    if htf_trend is None:
        return None
    return "htf_ranging" if htf_trend == "ranging" else "aligned" if htf_trend == direction else "against"


def annotate_htf(result: StructureResult, htf: StructureResult, htf_candles: list[Candle], htf_step) -> None:
    """Mark each event with the higher-timeframe trend as of the last HTF candle that had
    closed by the event's candle (no look-ahead)."""
    trend_at = htf_lookup(htf, htf_candles, htf_step)
    for ev in result.events:
        ev.htf_trend = trend_at(ev.ts)
        ev.htf_alignment = alignment(ev.direction, ev.htf_trend)
