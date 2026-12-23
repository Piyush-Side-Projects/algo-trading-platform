"""Reading the candles at the zone a long call sits on.

An order block, FVG or swing low says where to look; the candles that reach it say whether anyone is still
defending it. This module picks the one demand zone that matters for the stock's call (the setup's buy zone and
the order block or FVG inside it, else a zone that just broke, else the nearest support below the price) and reads
the latest visit:

* Approach: candles coming down into it big and fast with small wicks (momentum, the level is likely to break) or
  shrinking and slowing (the push is weakening, absorption is starting).
* Defended: a long lower wick in the zone, a close back up away from it, and volume behind that reaction (above the
  recent average, or the highest of the pullback). A strong bullish close above the zone counts like the wick.
* Broken: a close below the zone. It stays broken until a close back above the zone's top. A broken zone holds back
  any buy on it, also when the higher timeframe is bullish: when the candles at the zone disagree with structure,
  the candles win.
* Origin tags: the displacement that left the zone (size in average ranges, volume) and an absorption range just
  before it, when there was one.
<<<<<<< HEAD
* Fatigue: how many visits the zone has already held. Each one uses up part of the buyers' wall; once it has held
  `BookParams.exhausted_tests` tests, the next visit is likely to break it, so the buy is held (unless this visit is
  defended with volume).
* The questions for the call panel.
=======
* The five questions for the call panel.
>>>>>>> origin/main

The video this follows gives no numbers, so every threshold is a setting with a default.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.analysis.candles import CandleParams, measure
from app.analysis.fvg import Fvg
<<<<<<< HEAD
from app.analysis.level_book import BookParams, count_tests, fatigue, support_words
=======
>>>>>>> origin/main
from app.analysis.orderblocks import OrderBlock
from app.analysis.orderflow import Absorption
from app.analysis.seven_stage import StageSetup
from app.analysis.structure import Swing, avg_range
from app.analysis.volume import VolumeParams, volume_ratio
from app.core.models import Candle

CLOSED_OUTCOMES = {"stopped", "final", "t1_then_be"}


class ZoneReadParams(BaseModel):
    level_tolerance: float = Field(0.25, ge=0, le=3, description="A candle is at the zone within this many average ranges of its edges.")
    max_distance: float = Field(6.0, ge=0.5, le=50, description=(
        "Without a setup, read the nearest support only when it is within this many average ranges below the price."))
    approach_candles: int = Field(3, ge=2, le=10, description="Candles before the touch (or the last ones, if not there yet) that describe the approach.")
    approach_distance: float = Field(3.0, ge=0.5, le=20, description="Price this close to the zone (in average ranges) counts as approaching.")
    fast_ratio: float = Field(1.3, ge=1, le=5, description="Approach is big and fast when its candles average at least this many average ranges.")
    fast_body_pct: float = Field(0.6, ge=0.3, le=1, description="…and their bodies average at least this share of the range (small wicks).")
    slow_ratio: float = Field(0.8, ge=0.1, le=1, description="Approach is slowing when its candles average at most this many average ranges…")
    shrink_ratio: float = Field(0.75, ge=0.1, le=1, description="…or the last approach candle is at most this share of the first one's range.")
    wick_pct: float = Field(0.4, ge=0.1, le=0.9, description="Pushback: the lower wick is at least this share of the candle's range.")
    close_away_pct: float = Field(0.6, ge=0.5, le=1, description="Close away from the zone: in the top this share of the candle's range, and above the zone's middle.")
    bounce_body_pct: float = Field(0.5, ge=0.2, le=1, description="A bullish candle closing above the zone with at least this body share counts as a bounce.")
    defended_needs_volume: bool = Field(True, description="Defended needs volume behind the reaction; without it the zone is only being tested.")
    broken_memory: int = Field(10, ge=1, le=100, description="Without a setup, a zone broken within this many candles (and not reclaimed) is still the one shown.")
    absorption_gap: int = Field(3, ge=0, le=20, description="An absorption range counts as the zone's origin when it ends at most this many candles before the zone candle.")


class ZoneQuestion(BaseModel):
<<<<<<< HEAD
    key: str  # "approach" | "tests" | "wick" | "close" | "volume" | "structure"
=======
    key: str  # "approach" | "wick" | "close" | "volume" | "structure"
>>>>>>> origin/main
    question: str
    answer: str
    tone: str  # "good" | "bad" | "neutral" | "na"


class ZoneRead(BaseModel):
    kind: str  # "OB" | "FVG" | "swing_low" | "buy_zone"
    label: str
    top: float
    bottom: float
    known_index: int
    source: str  # "setup" | "broken" | "nearest"
    state: str  # "waiting" | "approaching" | "testing" | "defended" | "broken"
    say: str  # one plain line for the panel
    approach: str | None = None  # "fast" | "slowing" | "steady"
    touch_index: int | None = None
    reaction_index: int | None = None  # the candle that defended it
    break_index: int | None = None
    break_quality: str | None = None  # "sliced" (big, small wicks, high volume) | "thin" | "plain"
    volume_ratio: float | None = None  # of the reaction or break candle
    volume_confirmed: bool = False
    origin: list[str] = []  # displacement / absorption tags
<<<<<<< HEAD
    tests: int = 0  # visits the zone held before this one
    fatigue: str = "fresh"  # "fresh" | "tested" | "worn" | "exhausted"
=======
>>>>>>> origin/main
    questions: list[ZoneQuestion] = []
    hold_buy: str | None = None  # why a buy on this zone is held back, else None


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


class _Zone(BaseModel):
    kind: str
    label: str
    top: float
    bottom: float
    known_index: int
    origin_index: int | None = None  # the zone candle (OB) / gap middle candle (FVG)
    displacement_end: int | None = None
    displacement: float | None = None


def _ob(o: OrderBlock) -> _Zone:
    return _Zone(kind="OB", label=f"Order block ₹{o.low:,.2f}–{o.high:,.2f}", top=o.high, bottom=o.low, known_index=o.known_index,
                 origin_index=o.index, displacement_end=o.displacement_end, displacement=o.displacement)


def _fvg(g: Fvg) -> _Zone:
    return _Zone(kind="FVG", label=f"Fair value gap ₹{g.bottom:,.2f}–{g.top:,.2f}", top=g.top, bottom=g.bottom,
                 known_index=g.known_index, origin_index=g.index, displacement_end=g.index)


def _swing(s: Swing) -> _Zone:
    return _Zone(kind="swing_low", label=f"Swing low ₹{s.price:,.2f}", top=s.price, bottom=s.price, known_index=s.confirmed_index)


def _last_break(candles: list[Candle], z: _Zone) -> tuple[int | None, int | None]:
    """(index of the last close below the zone that is not yet reclaimed, index of the last reclaim)."""
    broke = reclaim = None
    for i in range(z.known_index + 1, len(candles)):
        c = candles[i].close
        if broke is None and c < z.bottom:
            broke = i
        elif broke is not None and c > z.top:
            broke, reclaim = None, i
    return broke, reclaim


def pick_zone(candles: list[Candle], setup: StageSetup | None, obs: list[OrderBlock], fvgs: list[Fvg], swings: list[Swing],
              p: ZoneReadParams, lookback: int) -> tuple[_Zone, str] | None:
    n = len(candles)
    if n < 3:
        return None
    zones = [_ob(o) for o in obs if o.direction == "bullish" and o.valid and o.known_index < n]
    zones += [_fvg(g) for g in fvgs if g.direction == "bullish" and g.known_index < n]
    # The setup's buy zone, and the order block (else FVG) that overlaps it most.
    if (setup is not None and setup.direction == "bullish" and setup.passed >= 1 and setup.zone
            and setup.outcome not in CLOSED_OUTCOMES):
        lo, hi = setup.zone
        def overlap(z: _Zone) -> float:
            return max(0.0, min(hi, z.top) - max(lo, z.bottom))
        inside = [z for z in zones if overlap(z) > 0]
        if inside:
            best = max(inside, key=lambda z: (z.kind == "OB", overlap(z), z.known_index))
            return best, "setup"
        k = setup.entry_index if setup.entry_index is not None else max(0, n - 1)
        return _Zone(kind="buy_zone", label=f"Buy zone ₹{lo:,.2f}–{hi:,.2f}", top=hi, bottom=lo,
                     known_index=min(k, setup.sweep_index + 1, n - 1)), "setup"
    zones += [_swing(s) for s in swings if s.kind == "low" and s.confirmed_index < n]
    last = candles[-1].close
    # A zone that broke recently and was not taken back: the most recent break.
    broken = []
    for z in zones:
        b, _ = _last_break(candles, z)
        if b is not None and b >= n - p.broken_memory:
            broken.append((b, z))
    if broken:
        return max(broken, key=lambda x: (x[0], x[1].kind == "OB"))[1], "broken"
    ar = avg_range(candles, n - 1, lookback) or 1.0
    below = [z for z in zones if _last_break(candles, z)[0] is None and z.bottom <= last
             and (last - z.top) <= p.max_distance * ar]
    if not below:
        return None
    return max(below, key=lambda z: (round(z.top, 2), z.kind == "OB", z.known_index)), "nearest"


def _approach(candles: list[Candle], end: int, p: ZoneReadParams, lookback: int) -> tuple[str, str]:
    """(fast | slowing | steady, a plain sentence) for the approach candles ending at `end`."""
    a0 = max(1, end - p.approach_candles + 1)
    idx = list(range(a0, end + 1))
    if len(idx) < 2:
        return "steady", "Too few candles to read the approach."
    ar = avg_range(candles, a0, lookback) or 1.0
    ms = [measure(candles[k]) for k in idx]
    rngs = [m["range"] / ar for m in ms]
    body = _avg([m["body_pct"] for m in ms])
    down = sum(1 for m in ms if m["direction"] == "bearish")
    vols = [candles[k].volume for k in idx]
    vol_falling = all(vols[k + 1] <= vols[k] for k in range(len(vols) - 1))
    if _avg(rngs) >= p.fast_ratio and body >= p.fast_body_pct and down * 2 > len(ms):
        return "fast", (f"Big, fast candles coming down ({_avg(rngs):.1f}× the average range, small wicks): "
                        "sellers have momentum, the zone is more likely to break.")
    if _avg(rngs) <= p.slow_ratio or rngs[-1] <= p.shrink_ratio * rngs[0]:
        extra = " on falling volume" if vol_falling else ""
        return "slowing", f"Candles shrinking into the zone{extra}: the push down is weakening, buyers may be absorbing."
    return "steady", "Ordinary candles into the zone: no clear speed-up or slow-down."


def _origin(candles: list[Candle], z: _Zone, absorptions: list[Absorption], vp: VolumeParams, p: ZoneReadParams) -> list[str]:
    out = []
    if z.origin_index is not None and z.displacement_end is not None:
        k0 = z.origin_index + (1 if z.kind == "OB" else 0)
        span = range(k0, min(len(candles), z.displacement_end + 1))
        vr = max((volume_ratio(candles, k, vp.lookback) for k in span if k > 0), default=0.0)
        size = f" of {z.displacement:.1f} average ranges" if z.displacement else ""
        vol = f"thin {vr:.1f}×" if vr <= vp.low_ratio else f"{vr:.1f}×"
        out.append(f"Displacement: left by a move up{size} on {vol} volume.")
    if z.origin_index is not None:
        a = next((a for a in reversed(absorptions) if a.status == "broke_up"
                  and z.origin_index - p.absorption_gap <= a.end_index <= z.origin_index + 1), None)
        if a is not None:
            out.append(f"Absorption first: {a.end_index - a.start_index + 1} tight candles ₹{a.low:,.2f}–{a.high:,.2f}, then the break up.")
    return out


def read_zone(candles: list[Candle], setup: StageSetup | None, obs: list[OrderBlock], fvgs: list[Fvg], swings: list[Swing],
              absorptions: list[Absorption], htf_trend: str | None, htf_name: str | None, cp: CandleParams | None = None,
<<<<<<< HEAD
              vp: VolumeParams | None = None, p: ZoneReadParams | None = None, bp: BookParams | None = None) -> ZoneRead | None:
    cp, vp, p, bp = cp or CandleParams(), vp or VolumeParams(), p or ZoneReadParams(), bp or BookParams()
=======
              vp: VolumeParams | None = None, p: ZoneReadParams | None = None) -> ZoneRead | None:
    cp, vp, p = cp or CandleParams(), vp or VolumeParams(), p or ZoneReadParams()
>>>>>>> origin/main
    picked = pick_zone(candles, setup, obs, fvgs, swings, p, cp.lookback)
    if picked is None:
        return None
    z, source = picked
    n = len(candles)
    last = n - 1
    tol = p.level_tolerance * (avg_range(candles, last, cp.lookback) or 0.0)
    mid = (z.top + z.bottom) / 2
    r = ZoneRead(kind=z.kind, label=z.label, top=round(z.top, 2), bottom=round(z.bottom, 2), known_index=z.known_index,
                 source=source, state="waiting", say="", origin=_origin(candles, z, absorptions, vp, p))
    broke, reclaim = _last_break(candles, z)
    start = (reclaim + 1) if reclaim is not None else z.known_index + 1

    def touches(i: int) -> bool:
        c = candles[i]
        return c.low <= z.top + tol and c.high >= z.bottom - tol

    # The latest visit: the last first-touch coming down from above.
    touch = None
    for i in range(max(start, 1), n):
        if touches(i) and not touches(i - 1) and candles[i - 1].low > z.top:
            touch = i
    if touch is None and broke is not None:
        touch = broke  # gapped straight through
    r.touch_index = touch
    end = (touch - 1) if touch is not None else last
    r.approach, approach_say = _approach(candles, end, p, cp.lookback)

    if broke is not None:
        m = measure(candles[broke])
        vr = volume_ratio(candles, broke, vp.lookback)
        prev_bodies = [measure(c)["body"] for c in candles[max(0, broke - cp.lookback):broke]]
        big = bool(prev_bodies) and m["body"] >= cp.large_body_ratio * _avg(prev_bodies)
        r.state, r.break_index, r.volume_ratio = "broken", broke, round(vr, 2)
        r.break_quality = "sliced" if big and m["lower_wick_pct"] <= 0.15 and vr >= vp.high_ratio else "thin" if vr <= vp.low_ratio else "plain"
        r.volume_confirmed = vr >= vp.high_ratio
        how = {"sliced": "sliced through on a big candle with high volume: nobody defended it",
               "thin": "closed through on thin volume: a close back above it would undo the break",
               "plain": "closed through it with no defense"}[r.break_quality]
        r.say = f"Broken: price {how}. Wait for a close back above ₹{z.top:,.2f}."
        r.hold_buy = f"Zone broken: {how}"
    elif touch is None:
        far = (candles[last].low - z.top) / ((avg_range(candles, last, cp.lookback)) or 1.0)
        if far <= p.approach_distance:
            r.state = "approaching"
            r.say = "Price is coming into the zone: read the candles as they reach it."
        else:
            r.state = "waiting"
            r.say = f"Price is {far:.1f} average ranges above the zone. Read the candles when it gets there."
    else:
        pull0 = max(range(max(z.known_index, start - 1), touch + 1), key=lambda k: candles[k].high)  # top of the pullback
        pull_max = max(candles[k].volume for k in range(pull0, n))
        best = None
        for j in range(touch, n):
            c, m = candles[j], measure(candles[j])
            in_zone = c.low <= z.top + tol
            wick = in_zone and m["lower_wick_pct"] >= p.wick_pct and m["close_location"] >= p.close_away_pct and c.close > mid
            bounce = (m["direction"] == "bullish" and c.close > z.top and m["body_pct"] >= p.bounce_body_pct
                      and m["close_location"] >= p.close_away_pct and (in_zone or (j > 0 and candles[j - 1].low <= z.top + tol)))
            if wick or bounce:
                vr = volume_ratio(candles, j, vp.lookback)
                ok = vr >= vp.high_ratio or c.volume >= pull_max
                if best is None or (ok and not best[2]):
                    best = (j, vr, ok, "wick" if wick else "bounce")
                if ok:
                    break
        if best is not None:
            j, vr, ok, how = best
            r.reaction_index, r.volume_ratio, r.volume_confirmed = j, round(vr, 2), ok
            what = "a long lower wick and a close back up" if how == "wick" else "a strong close back above the zone"
            if ok or not p.defended_needs_volume:
                r.state = "defended"
                vol = f"{vr:.1f}× volume" + (", the highest of the pullback" if candles[j].volume >= pull_max else "")
                r.say = f"Defended: {what} on {vol}. Buyers are still home."
            else:
                r.state = "testing"
                r.say = f"Pushback with {what}, but on thin {vr:.1f}× volume: not proof anyone is defending yet."
        else:
            r.state = "testing"
            r.say = "Price is in the zone with no pushback yet."
    # The visit is over once price has climbed well clear of the zone again: wait for the next one.
    ar = avg_range(candles, last, cp.lookback) or 1.0
    far = (candles[last].low - z.top) / ar
    if r.state in ("defended", "testing") and far > p.approach_distance:
        was = "defended" if r.state == "defended" else "only tested"
        r.state = "waiting"
        r.say = f"Price is {far:.1f} average ranges above the zone; it was {was} on the last visit. Read the candles when it returns."
<<<<<<< HEAD
    # Fatigue: the visits this zone held before the current one (all of them once price has left it again).
    t = count_tests(candles, z.top, z.bottom, "support", start, last, bp)
    current = r.touch_index if r.state in ("testing", "defended", "broken") else None
    prior = [k for k in t.tests if current is None or k < current]
    r.tests, r.fatigue = len(prior), fatigue(len(prior), bp)
    tests_say, tests_tone = support_words(len(prior), t.bounces[:len(prior)], bp)
    if (bp.hold_exhausted and r.fatigue == "exhausted" and r.hold_buy is None and r.state != "defended"):
        r.hold_buy = f"Zone already held {len(prior)} tests: the buyers are likely used up"
        r.say += f" Held {len(prior)} tests already: the next visit is likely to break it, so no buy here."
    r.questions = _questions(candles, r, z, approach_say, htf_trend, htf_name, vp, p)
    r.questions.insert(1, ZoneQuestion(key="tests", question="How many times has the zone been tested?", answer=tests_say, tone=tests_tone))
=======
    r.questions = _questions(candles, r, z, approach_say, htf_trend, htf_name, vp, p)
>>>>>>> origin/main
    return r


def _questions(candles: list[Candle], r: ZoneRead, z: _Zone, approach_say: str, htf_trend: str | None, htf_name: str | None,
               vp: VolumeParams, p: ZoneReadParams) -> list[ZoneQuestion]:
    at = r.touch_index is not None
    qs = [ZoneQuestion(key="approach", question="Candles coming in: big and fast, or small and slowing?", answer=approach_say,
                       tone={"fast": "bad", "slowing": "good"}.get(r.approach or "", "neutral"))]
    if not at:
        na = "Not at the zone yet."
        qs += [ZoneQuestion(key=k, question=q, answer=na, tone="na") for k, q in (
            ("wick", "Is a wick forming at the zone?"), ("close", "Where did the candle close?"), ("volume", "What does volume say?"))]
    else:
        visit = range(r.touch_index, len(candles))
        wick = next((k for k in visit if candles[k].low <= z.top and measure(candles[k])["lower_wick_pct"] >= p.wick_pct), None)
        qs.append(ZoneQuestion(key="wick", question="Is a wick forming at the zone?",
                               answer=(f"Yes: a long lower wick on {candles[wick].ts:%d %b}, buyers pushed back." if wick is not None
                                       else "No pushback wick yet."), tone="good" if wick is not None else "neutral"))
        k = r.break_index if r.break_index is not None else r.reaction_index if r.reaction_index is not None else len(candles) - 1
        c = candles[k].close
        where = ("through the zone (below ₹{:,.2f})".format(z.bottom) if c < z.bottom else
                 "back above the zone" if c > z.top else "inside the zone")
        qs.append(ZoneQuestion(key="close", question="Where did the candle close?", answer=f"Closed {where} at ₹{c:,.2f}.",
                               tone="bad" if c < z.bottom else "good" if c > z.top else "neutral"))
        vr = r.volume_ratio if r.volume_ratio is not None else volume_ratio(candles, k, vp.lookback)
        if r.state == "broken":
            ans, tone = ((f"High, {vr:.1f}× average: real selling behind the break.", "bad") if vr >= vp.high_ratio else
                         (f"Thin, {vr:.1f}× average: the break may not hold.", "neutral"))
        elif r.reaction_index is not None:
            ans, tone = ((f"{vr:.1f}× average behind the pushback: real money defending.", "good") if r.volume_confirmed else
                         (f"Only {vr:.1f}× average behind the pushback: a thin reaction.", "neutral"))
        else:
            ans, tone = f"{vr:.1f}× average on the latest candle, no reaction to confirm.", "neutral"
        qs.append(ZoneQuestion(key="volume", question="What does volume say?", answer=ans, tone=tone))
    tf = {"1w": "Weekly", "1d": "Daily"}.get(htf_name or "", "Higher timeframe")
    if htf_trend not in ("bullish", "bearish"):
        qs.append(ZoneQuestion(key="structure", question="Does it agree with the higher timeframe?",
                               answer=f"{tf} structure is ranging: the candles at the zone decide.", tone="neutral"))
    elif r.state == "broken" and htf_trend == "bullish":
        qs.append(ZoneQuestion(key="structure", question="Does it agree with the higher timeframe?",
                               answer=f"No: {tf} is bullish but the zone broke. The candles win, so no buy here.", tone="bad"))
    elif r.state == "defended" and htf_trend == "bearish":
        qs.append(ZoneQuestion(key="structure", question="Does it agree with the higher timeframe?",
                               answer=f"No: {tf} is bearish but buyers defended the zone. The candles win over structure here.", tone="neutral"))
    else:
        agree = htf_trend == "bullish"
        qs.append(ZoneQuestion(key="structure", question="Does it agree with the higher timeframe?",
                               answer=f"{'Yes' if agree else 'No'}: {tf} is {htf_trend}.", tone="good" if agree else "bad"))
    return qs
