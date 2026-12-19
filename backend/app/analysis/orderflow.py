"""Order flow read through candles (video 17).

Candles are the lagging record of order flow: who dominated, where the other side was absorbed, and
whether a key level was defended. Everything here is confirmation for the structure, never a signal on
its own.

* Per candle: the video's table (large bullish / bearish body, small body, long upper / lower wick), with
  "active defense" when the long wick sits on a key level, plus large candle x volume: genuine commitment
  (high volume) vs thin and reversal-prone (low volume).
* Absorption: a tight sideways range at a key level (swing, order block or FVG), then the breakout direction
  once it resolves (the side that was absorbing).
* Reaction at key levels: shrinking candles then a rejection wick = defense; large, wickless candles on high
  volume = unchallenged (more likely to break); a close straight through an order block = defender exited.
  A conflict warning when structure expects the level to hold but flow charges through it.
* The five-question checklist for any candle.

Body sizes reuse the candle analyzer's settings (large / small vs the recent average body, rejection wick
share) and volume reuses the volume settings (high / low vs the recent average).
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.analysis.candles import CandleParams, measure
from app.analysis.fvg import Fvg
from app.analysis.orderblocks import OrderBlock
from app.analysis.structure import Swing, avg_range
from app.analysis.volume import VolumeParams, volume_ratio
from app.core.models import Candle


class OrderFlowParams(BaseModel):
    tiny_wick_pct: float = Field(0.15, ge=0, le=0.5, description=(
        "Aggressive candle: the wick on its leading side is at most this share of the range ('no wick')."))
    level_tolerance: float = Field(0.25, ge=0, le=5, description=(
        "A candle is 'at' a key level within this many average ranges of it."))
    absorption_min_candles: int = Field(4, ge=2, le=50, description="Candles a tight range needs to count as absorption.")
    absorption_max_range: float = Field(1.5, ge=0.2, le=10, description=(
        "Absorption range: its full height is at most this many average candle ranges."))
    breakout_window: int = Field(10, ge=1, le=100, description="Candles after the range in which a close outside it decides the direction.")
    approach_candles: int = Field(3, ge=2, le=20, description="Candles before touching a level that describe the approach.")
    defense_wick_pct: float = Field(0.4, ge=0.1, le=1, description=(
        "Defense: after shrinking candles, a wick toward the level of at least this share of the range."))
    resolve_candles: int = Field(5, ge=1, le=50, description="Candles after the touch that decide held vs broke.")


ELEMENT_TEXT = {
    "large_bullish_body": "Large bullish body: buy flow dominated from open to close; sellers were absorbed.",
    "large_bearish_body": "Large bearish body: sell flow dominated and overwhelmed resting buy orders.",
    "small_body": "Small body: buy and sell flow roughly balanced; neither side took control.",
    "long_upper_wick": "Long upper wick: buy flow pushed up, then sell flow stepped in and rejected it.",
    "long_lower_wick": "Long lower wick: sell flow drove price down, then buy flow absorbed it and pushed back up.",
}


class LevelRef(BaseModel):
    kind: str  # "swing_high" | "swing_low" | "OB" | "FVG"
    direction: str | None = None  # for OB / FVG
    top: float
    bottom: float
    known_index: int
    end_index: int | None = None  # invalidated / closed through from this candle on
    label: str

    def live(self, i: int) -> bool:
        return self.known_index <= i and (self.end_index is None or i < self.end_index)


class CandleFlow(BaseModel):
    index: int
    elements: list[str]
    read: str
    defense: str | None = None  # "buyers" | "sellers" when a long wick sits on a key level
    commitment: str | None = None  # "genuine" | "thin" (large candles only)
    aggressive: str | None = None  # "bullish" | "bearish": large body, no wick on the leading side
    volume_ratio: float
    levels: list[str] = []  # key levels the candle traded at
    checklist: list[str] = []  # answers to the five questions


class Absorption(BaseModel):
    start_index: int
    end_index: int
    high: float
    low: float
    level: str  # the key level it formed at
    status: str  # "forming" | "broke_up" | "broke_down" | "expired"
    breakout_index: int | None = None
    aggressive_breakout: bool = False
    note: str = ""


class Reaction(BaseModel):
    level: str
    level_kind: str
    side: str  # "support" (approached from above) | "resistance" (from below)
    touch_index: int
    approach: str  # "defense" | "unchallenged" | "mixed"
    outcome: str  # "held" | "broke" | "pending"
    outcome_index: int | None = None
    defender_exited: bool = False
    expected_hold: bool = False  # structure expects it to hold (OB / FVG / swing on the trend side)
    conflict: bool = False
    note: str


class OrderFlowResult(BaseModel):
    candles: list[CandleFlow]
    absorptions: list[Absorption]
    reactions: list[Reaction]


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def key_levels(swings: list[Swing], obs: list[OrderBlock], fvgs: list[Fvg], candles: list[Candle] | None = None) -> list[LevelRef]:
    out = []
    for s in swings:  # a swing stays a level until a candle closes beyond it
        end = None
        if candles:
            end = next((k for k in range(s.confirmed_index + 1, len(candles))
                        if (candles[k].close > s.price if s.kind == "high" else candles[k].close < s.price)), None)
        out.append(LevelRef(kind=f"swing_{s.kind}", top=s.price, bottom=s.price, known_index=s.confirmed_index, end_index=end,
                            label=f"{s.label or ('swing high' if s.kind == 'high' else 'swing low')} {s.price:,.2f}"))
    out += [LevelRef(kind="OB", direction=o.direction, top=o.high, bottom=o.low, known_index=o.known_index,
                     end_index=o.invalidated_index, label=f"{o.direction} OB {o.low:,.2f}–{o.high:,.2f}") for o in obs if o.valid]
    out += [LevelRef(kind="FVG", direction=g.direction, top=g.top, bottom=g.bottom, known_index=g.known_index,
                     end_index=g.invalidated_index if g.invalidated_index is not None else
                     (g.reaction_index if g.status == "mitigated" else None),
                     label=f"{g.direction} FVG {g.bottom:,.2f}–{g.top:,.2f}") for g in fvgs]
    return out


def _touches(c: Candle, lv: LevelRef, tol: float) -> bool:
    return c.low <= lv.top + tol and c.high >= lv.bottom - tol


def read_candles(candles: list[Candle], levels: list[LevelRef], cp: CandleParams, vp: VolumeParams,
                 p: OrderFlowParams) -> list[CandleFlow]:
    ms = [measure(c) for c in candles]
    out = []
    for i, (c, m) in enumerate(zip(candles, ms)):
        prev_bodies = [x["body"] for x in ms[max(0, i - cp.lookback):i]]
        avg_body = _avg(prev_bodies)
        vr = volume_ratio(candles, i, vp.lookback) if i else 0.0
        els: list[str] = []
        large = avg_body > 0 and m["body"] >= cp.large_body_ratio * avg_body and m["direction"] != "neutral"
        if large:
            els.append(f"large_{m['direction']}_body")
        elif m["range"] <= 0 or (avg_body > 0 and m["body"] <= cp.small_body_ratio * avg_body):
            els.append("small_body")
        if m["upper_wick_pct"] >= cp.rejection_wick_pct:
            els.append("long_upper_wick")
        if m["lower_wick_pct"] >= cp.rejection_wick_pct:
            els.append("long_lower_wick")
        tol = p.level_tolerance * avg_range(candles, i, cp.lookback)
        at = [lv for lv in levels if lv.live(i) and _touches(c, lv, tol)]
        cf = CandleFlow(index=i, elements=els, read="", volume_ratio=round(vr, 2), levels=[lv.label for lv in at])
        # Long wick on a key level = active defense (the table's lower-wick case, and its mirror).
        if "long_lower_wick" in els and any(lv.bottom - tol <= c.low <= lv.top + tol for lv in at):
            cf.defense = "buyers"
        elif "long_upper_wick" in els and any(lv.bottom - tol <= c.high <= lv.top + tol for lv in at):
            cf.defense = "sellers"
        if large:
            cf.commitment = "genuine" if vr >= vp.high_ratio else "thin" if vr <= vp.low_ratio else None
            lead = m["upper_wick_pct"] if m["direction"] == "bullish" else m["lower_wick_pct"]
            if lead <= p.tiny_wick_pct:
                cf.aggressive = m["direction"]
        parts = [ELEMENT_TEXT[e] for e in els] or ["Ordinary candle: no clear order-flow footprint."]
        if cf.defense:
            parts.append(f"At a key level, so this signals active defense by {cf.defense}.")
        if cf.commitment == "genuine":
            parts.append(f"Large candle on {vr:.1f}x volume: genuine commitment.")
        elif cf.commitment == "thin":
            parts.append(f"Large candle on only {vr:.1f}x volume: thin liquidity, more prone to reverse.")
        cf.read = " ".join(parts)
        out.append(cf)
    return out


def checklist(cf: CandleFlow, c: Candle, in_absorption: bool, vp: VolumeParams) -> list[str]:
    m = measure(c)
    loc = m["close_location"]
    balance = ("Buyers in control" if loc >= 0.67 else "Sellers in control" if loc <= 0.33 else "Roughly balanced")
    q1 = f"{balance}: closed {loc:.0%} up its range, {m['direction']} body {m['body_pct']:.0%} of the range."
    if in_absorption:
        q2 = "Yes: inside a tight range at a key level, where one side is quietly absorbing the other."
    elif cf.defense:
        q2 = f"Yes: the long wick at a key level shows {cf.defense} absorbing the opposite flow."
    else:
        q2 = "No sign of absorption on this candle."
    q3 = (f"Yes, aggressive {cf.aggressive} flow: large body with no wick on its leading side." if cf.aggressive
          else "Large body, but with a wick on its leading side." if any(e.startswith("large") for e in cf.elements)
          else "No aggressive flow.")
    wicks = [e for e in cf.elements if "wick" in e]
    q4 = ("Yes: " + " and ".join("upper wick (sellers rejected higher prices)" if e == "long_upper_wick"
                                 else "lower wick (buyers rejected lower prices)" for e in wicks)) + "." if wicks else "No rejection wick."
    if m["direction"] == "neutral":
        q5 = f"Volume {cf.volume_ratio:.1f}x average, but no direction to confirm."
    elif cf.volume_ratio >= vp.high_ratio:
        q5 = f"Yes: volume {cf.volume_ratio:.1f}x average backs the {m['direction']} move."
    elif cf.volume_ratio <= vp.low_ratio:
        q5 = f"No: volume only {cf.volume_ratio:.1f}x average, conviction is thin."
    else:
        q5 = f"Neutral: volume {cf.volume_ratio:.1f}x average."
    return [q1, q2, q3, q4, q5]


def find_absorptions(candles: list[Candle], levels: list[LevelRef], cp: CandleParams,
                     p: OrderFlowParams) -> list[Absorption]:
    out: list[Absorption] = []
    i, n = 1, len(candles)
    while i < n:
        avg = avg_range(candles, i, cp.lookback)
        if avg <= 0:
            i += 1
            continue
        hi, lo, j = candles[i].high, candles[i].low, i
        while j + 1 < n and max(hi, candles[j + 1].high) - min(lo, candles[j + 1].low) <= p.absorption_max_range * avg:
            j += 1
            hi, lo = max(hi, candles[j].high), min(lo, candles[j].low)
        if j - i + 1 >= p.absorption_min_candles and hi - lo <= p.absorption_max_range * avg:
            tol = p.level_tolerance * avg
            lv = next((x for x in levels if x.live(j) and lo <= x.top + tol and hi >= x.bottom - tol), None)
            if lv is not None:
                a = Absorption(start_index=i, end_index=j, high=hi, low=lo, level=lv.label, status="forming")
                for k in range(j + 1, min(n, j + 1 + p.breakout_window)):
                    c = candles[k]
                    if c.close > hi or c.close < lo:
                        up = c.close > hi
                        m = measure(c)
                        a.status, a.breakout_index = ("broke_up" if up else "broke_down"), k
                        prev = [measure(x)["body"] for x in candles[max(0, k - cp.lookback):k]]
                        a.aggressive_breakout = bool(prev) and m["body"] >= cp.large_body_ratio * _avg(prev)
                        break
                else:
                    if j + p.breakout_window < n:
                        a.status = "expired"
                who = {"broke_up": "buyers were absorbing sellers", "broke_down": "sellers were absorbing buyers"}
                a.note = (f"{j - i + 1} tight candles ({lo:,.2f}–{hi:,.2f}) at {lv.label}. "
                          + (f"Broke {'up' if a.status == 'broke_up' else 'down'}{' aggressively' if a.aggressive_breakout else ''}: "
                             f"{who[a.status]}." if a.status in who else
                             "Still forming: watch which side breaks." if a.status == "forming" else "No breakout followed."))
                out.append(a)
                i = j + 1
                continue
        i += 1
    return out


def find_reactions(candles: list[Candle], levels: list[LevelRef], flows: list[CandleFlow], trend_by_bar: list[str],
                   cp: CandleParams, vp: VolumeParams, p: OrderFlowParams) -> list[Reaction]:
    out: list[Reaction] = []
    n = len(candles)
    for lv in levels:
        k0 = lv.known_index + 1
        if k0 >= n:
            continue
        prev_touch = True  # require price to be away from the level before an approach counts
        for t in range(k0, n):
            if lv.end_index is not None and t > lv.end_index:
                break  # the candle that closed through still counts as the final test
            c = candles[t]
            tol = p.level_tolerance * avg_range(candles, t, cp.lookback)
            touching = _touches(c, lv, tol)
            if not touching:
                prev_touch = False
                continue
            if prev_touch:
                continue
            prev_touch = True
            prior = candles[t - 1]
            side = "support" if prior.low > lv.top else "resistance" if prior.high < lv.bottom else None
            if side is None:
                continue
            out.append(_reaction(candles, lv, side, t, flows, trend_by_bar, cp, vp, p))
            if out[-1].outcome == "broke":
                break  # a broken level is spent
    out.sort(key=lambda r: r.touch_index)
    return out


def _reaction(candles: list[Candle], lv: LevelRef, side: str, t: int, flows: list[CandleFlow], trend_by_bar: list[str],
              cp: CandleParams, vp: VolumeParams, p: OrderFlowParams) -> Reaction:
    sup = side == "support"
    a0 = max(0, t - p.approach_candles + 1)
    approach = list(range(a0, t + 1))
    bodies = [measure(candles[k])["body"] for k in approach]
    shrinking = len(bodies) >= 2 and all(bodies[k + 1] <= bodies[k] for k in range(len(bodies) - 2)) and bodies[-2] <= bodies[0]
    react = range(t, min(len(candles), t + 3))
    key = "lower_wick_pct" if sup else "upper_wick_pct"
    wick = next((k for k in react if measure(candles[k])[key] >= p.defense_wick_pct), None)
    toward = "bearish" if sup else "bullish"
    charging = [k for k in approach if flows[k].aggressive == toward]
    loud = any(flows[k].volume_ratio >= vp.high_ratio for k in charging)
    if charging and loud and wick is None:
        kind = "unchallenged"
    elif wick is not None and shrinking:
        kind = "defense"
    else:
        kind = "mixed"
    outcome, oi = "pending", None
    reacted = wick is not None
    for k in range(t, min(len(candles), t + 1 + p.resolve_candles)):
        c = candles[k]
        if (c.close < lv.bottom) if sup else (c.close > lv.top):
            outcome, oi = "broke", k
            break
    else:
        if t + p.resolve_candles < len(candles):
            outcome, oi = "held", t + p.resolve_candles
    trend = trend_by_bar[t] if t < len(trend_by_bar) else "ranging"
    expected = (lv.kind in ("OB", "FVG") and lv.direction == ("bullish" if sup else "bearish")) or \
               (lv.kind in ("swing_low", "swing_high") and trend == ("bullish" if sup else "bearish"))
    exited = lv.kind == "OB" and outcome == "broke" and not reacted
    conflict = expected and kind == "unchallenged"
    lvl = "support" if sup else "resistance"
    msg = {"defense": f"Shrinking, hesitant candles into {lvl}, then a rejection wick: the level is being defended.",
           "unchallenged": f"Large, wickless candles on high volume into {lvl}: the approaching side is unchallenged, "
                           "so the level is more likely to break.",
           "mixed": f"No clear defense or aggression into {lvl}."}[kind]
    if exited:
        msg += " Closed straight through the order block without a reaction: the defender exited or was overwhelmed."
    elif outcome != "pending":
        msg += f" Level {'held' if outcome == 'held' else 'broke'}."
    if conflict:
        msg += " Warning: structure expects this level to hold, but order flow is charging into it."
    return Reaction(level=lv.label, level_kind=lv.kind, side=side, touch_index=t, approach=kind, outcome=outcome,
                    outcome_index=oi, defender_exited=exited, expected_hold=expected, conflict=conflict, note=msg)


def analyze_order_flow(candles: list[Candle], swings: list[Swing], obs: list[OrderBlock], fvgs: list[Fvg],
                       trend_by_bar: list[str], cp: CandleParams | None = None, vp: VolumeParams | None = None,
                       p: OrderFlowParams | None = None) -> OrderFlowResult:
    cp, vp, p = cp or CandleParams(), vp or VolumeParams(), p or OrderFlowParams()
    levels = key_levels(swings, obs, fvgs, candles)
    flows = read_candles(candles, levels, cp, vp, p)
    absorptions = find_absorptions(candles, levels, cp, p)
    inside = {k for a in absorptions for k in range(a.start_index, a.end_index + 1)}
    for f, c in zip(flows, candles):
        f.checklist = checklist(f, c, f.index in inside, vp)
    return OrderFlowResult(candles=flows, absorptions=absorptions,
                           reactions=find_reactions(candles, levels, flows, trend_by_bar, cp, vp, p))
