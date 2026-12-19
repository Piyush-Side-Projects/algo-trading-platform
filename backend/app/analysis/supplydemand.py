"""Supply and demand zones (video 18).

Work backward from a significant displacement to the origin: the last candle, or small cluster of basing
candles, right before the move. The zone is a price RANGE, not a line, and any part of it can react.

* Supply (before a sharp drop): top = highest high of the origin candles, bottom = lowest close of the origin
  candles. Demand (before a sharp rally) mirrors it: bottom = lowest low, top = highest close.
* Quality: aggressive departure (large-bodied candles with small wicks), a strong move, and little time at
  the origin (extended consolidations score lower).
* Freshness: every return into the zone is a visit. Fresh = never revisited; each visit consumes orders; by
  the third visit without a strong reaction the zone is weakened. A close through the zone invalidates it.
* Order block nested inside: the exact last opposing candle (video 12) gives a sharper entry in the zone.
* Execution: on a visit, wait for confirmation inside the zone (rejection candle, close back out of the zone,
  or an internal CHoCH as the lower-timeframe proxy). Entry on that close, stop beyond the whole zone
  including wicks, target the next opposing zone or untaken swing, with R:R.

Analysis only: nothing places an order, and outcomes are hypothetical.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.analysis.candles import measure
from app.analysis.orderblocks import OrderBlock
from app.analysis.structure import QualityCheck, StructureEvent, Swing, avg_range
from app.core.models import Candle


class SupplyDemandParams(BaseModel):
    lookback: int = Field(10, ge=2, le=100, description="Candles before the move used for the average range.")
    displacement_ratio: float = Field(2.0, ge=0.5, le=20, description=(
        "Significant move: the departure covers at least this many average ranges."))
    max_departure_candles: int = Field(3, ge=1, le=10, description="Same-direction candles the departure may take.")
    max_base_candles: int = Field(6, ge=1, le=30, description="Most origin (basing) candles counted before the move.")
    base_body_ratio: float = Field(0.6, ge=0, le=3, description=(
        "A basing candle's body is at most this many average ranges (the last candle before the move always counts)."))
    aggressive_body_pct: float = Field(0.6, ge=0, le=1, description=(
        "Aggressive departure: departure candles average at least this body share of their range (small wicks)."))
    strong_move_ratio: float = Field(3.0, ge=0.5, le=30, description="Strong move: departure of at least this many average ranges.")
    short_base: int = Field(2, ge=1, le=10, description="Minimal time at the origin: at most this many basing candles.")
    reaction_ratio: float = Field(1.0, ge=0, le=10, description=(
        "Strong reaction on a visit: price moves this many average ranges away from the zone within the window."))
    react_window: int = Field(5, ge=1, le=50, description="Candles after a visit used to judge its reaction.")
    weakened_visits: int = Field(3, ge=2, le=10, description="Visits after which a zone with no strong reaction is weakened.")
    confirm_window: int = Field(5, ge=1, le=50, description="Candles into a visit in which a confirmation must appear.")
    rejection_close: float = Field(0.67, ge=0.5, le=1, description="Rejection candle: closes this far toward the trade side of its range.")
    stop_buffer_pct: float = Field(0.05, ge=0, le=2, description="Stop this % beyond the whole zone.")
    min_rr: float = Field(2.0, ge=0.5, le=20, description="Risk:reward at or above this is flagged.")


class ZoneSetup(BaseModel):
    visit: int  # 1 = first return
    touch_index: int
    entry_index: int
    entry_ts: datetime
    confirmation: str  # "rejection candle" | "close back out" | "internal CHoCH"
    entry: float
    stop: float
    target: float | None = None
    target_source: str | None = None
    rr: float | None = None
    meets_rr: bool = False
    outcome: str = "open"  # "target" | "stopped" | "open" (hypothetical)
    outcome_index: int | None = None
    result_r: float | None = None


class SdZone(BaseModel):
    id: int
    kind: str  # "supply" | "demand"
    direction: str  # "bearish" (supply) | "bullish" (demand)
    top: float
    bottom: float
    base_start: int
    base_end: int  # last candle before the move
    departure_end: int
    known_index: int  # the zone exists once the departure has completed
    ts: datetime
    base_candles: int
    move_ratio: float  # departure size in average ranges
    checks: list[QualityCheck]
    score: int
    quality: str  # "high" | "medium" | "low"
    visits: list[int] = []  # candle index of each return into the zone
    strong_reactions: int = 0
    status: str = "fresh"  # "fresh" | "tested" | "weakened" | "invalidated"
    pd_location: str | None = None  # video 24, see OrderBlock.pd_location
    pd_weight: str | None = None
    invalidated_index: int | None = None
    ob_id: int | None = None
    ob_top: float | None = None  # sharper entry inside the zone
    ob_bottom: float | None = None
    setups: list[ZoneSetup] = []
    note: str = ""


def find_zones(candles: list[Candle], p: SupplyDemandParams) -> list[SdZone]:
    out: list[SdZone] = []
    ms = [measure(c) for c in candles]
    n, d = len(candles), 1
    while d < n:
        avg = avg_range(candles, d, p.lookback)
        dirn = ms[d]["direction"]
        if avg <= 0 or dirn == "neutral":
            d += 1
            continue
        e, hit = d, None
        while e < n and e - d < p.max_departure_candles and ms[e]["direction"] == dirn:
            move = (candles[e].close - candles[d].open) * (1 if dirn == "bullish" else -1)
            if move >= p.displacement_ratio * avg:
                hit = (e, move)
                break
            e += 1
        if hit is None:
            d += 1
            continue
        e, move = hit
        while e + 1 < n and ms[e + 1]["direction"] == dirn and ms[e + 1]["body"] > p.base_body_ratio * avg:
            e += 1  # the departure keeps going: include it, so the next candle isn't read as a new origin
        move = (candles[e].close - candles[d].open) * (1 if dirn == "bullish" else -1)
        b = d - 1
        while b - 1 >= 0 and d - b < p.max_base_candles and ms[b - 1]["body"] <= p.base_body_ratio * avg:
            b -= 1
        base = candles[b:d]
        bull = dirn == "bullish"
        if bull:  # demand
            bottom, top = min(c.low for c in base), max(c.close for c in base)
        else:  # supply
            top, bottom = max(c.high for c in base), min(c.close for c in base)
        if top <= bottom:
            top, bottom = max(c.high for c in base), min(c.low for c in base)
        dep = ms[d:e + 1]
        body_share = sum(x["body_pct"] for x in dep) / len(dep)
        ratio = move / avg
        checks = [
            QualityCheck(name="aggressive_departure", passed=body_share >= p.aggressive_body_pct,
                         detail=f"Departure candles average {body_share:.0%} body (small wicks = aggressive)."),
            QualityCheck(name="strong_move", passed=ratio >= p.strong_move_ratio,
                         detail=f"Move of {ratio:.1f} average ranges in {e - d + 1} candle(s)."),
            QualityCheck(name="time_at_origin", passed=len(base) <= p.short_base,
                         detail=f"{len(base)} candle(s) at the origin " +
                                ("(brief pause, stronger)." if len(base) <= p.short_base else "(extended consolidation, weaker).")),
        ]
        score = sum(1 for c in checks if c.passed)
        out.append(SdZone(id=len(out), kind="demand" if bull else "supply", direction=dirn, top=top, bottom=bottom,
                          base_start=b, base_end=d - 1, departure_end=e, known_index=e, ts=candles[b].ts,
                          base_candles=len(base), move_ratio=round(ratio, 2), checks=checks, score=score,
                          quality="high" if score == 3 else "medium" if score == 2 else "low"))
        d = e + 1
    return out


def _target(z: SdZone, entry: float, t: int, zones: list[SdZone], swings: list[Swing], candles: list[Candle]):
    bull = z.direction == "bullish"
    best = None
    for o in zones:  # next opposing zone, known and still valid at t
        if o.direction == z.direction or o.known_index > t or (o.invalidated_index is not None and o.invalidated_index <= t):
            continue
        lvl = o.bottom if bull else o.top
        if (lvl > entry) if bull else (lvl < entry):
            if best is None or ((lvl < best[0]) if bull else (lvl > best[0])):
                best = (lvl, f"next {o.kind} zone")
    for s in swings:  # or an untaken swing
        if s.confirmed_index > t or s.kind != ("high" if bull else "low"):
            continue
        if not ((s.price > entry) if bull else (s.price < entry)):
            continue
        later = candles[s.index + 1:t + 1]
        if any(c.high > s.price for c in later) if bull else any(c.low < s.price for c in later):
            continue
        if best is None or ((s.price < best[0]) if bull else (s.price > best[0])):
            best = (s.price, f"swing {s.kind}")
    return best


def track(candles: list[Candle], zones: list[SdZone], swings: list[Swing], internal_events: list[StructureEvent],
          obs: list[OrderBlock], p: SupplyDemandParams) -> None:
    choch = {(e.index, e.direction) for e in internal_events if e.kind == "CHoCH"}
    n = len(candles)
    for z in zones:
        bull = z.direction == "bullish"
        # nested order block: same direction, its candle inside the origin, overlapping the zone
        ob = next((o for o in obs if o.direction == z.direction and z.base_start <= o.index <= z.departure_end
                   and o.low <= z.top and o.high >= z.bottom), None)
        if ob:
            z.ob_id, z.ob_top, z.ob_bottom = ob.id, min(ob.high, z.top), max(ob.low, z.bottom)
        outside = True
        for t in range(z.known_index + 1, n):
            c = candles[t]
            if (c.close < z.bottom) if bull else (c.close > z.top):
                z.status, z.invalidated_index = "invalidated", t
                break
            inside = c.low <= z.top and c.high >= z.bottom
            if not inside:
                outside = True
                continue
            if not outside:
                continue
            outside = False
            z.visits.append(t)
            avg = avg_range(candles, t, p.lookback)
            window = candles[t + 1:t + 1 + p.react_window]
            away = (max((x.high for x in window), default=c.high) - z.top) if bull else (z.bottom - min((x.low for x in window), default=c.low))
            strong = avg > 0 and away >= p.reaction_ratio * avg and not any(
                (x.close < z.bottom) if bull else (x.close > z.top) for x in window)
            z.strong_reactions += int(strong)
            if len(z.visits) >= p.weakened_visits and not strong:
                z.status = "weakened"
            elif z.status == "fresh":
                z.status = "tested"
            s = _confirm(candles, z, t, choch, zones, swings, p)
            if s:
                z.setups.append(s)
    for z in zones:
        z.note = (f"{z.quality.capitalize()}-quality {z.kind} zone {z.bottom:,.2f}–{z.top:,.2f} ({z.score}/3), "
                  + {"fresh": "fresh (never revisited)", "tested": f"visited {len(z.visits)}x",
                     "weakened": f"weakened after {len(z.visits)} visits", "invalidated": "invalidated (closed through)"}[z.status]
                  + (f"; order block {z.ob_bottom:,.2f}–{z.ob_top:,.2f} inside gives a sharper entry." if z.ob_id is not None else "."))


def _confirm(candles: list[Candle], z: SdZone, t: int, choch: set, zones: list[SdZone], swings: list[Swing],
             p: SupplyDemandParams) -> ZoneSetup | None:
    bull = z.direction == "bullish"
    for j in range(t, min(len(candles), t + p.confirm_window)):
        c = candles[j]
        if (c.close < z.bottom) if bull else (c.close > z.top):
            return None
        m = measure(c)
        conf = None
        if (j, z.direction) in choch:
            conf = "internal CHoCH"
        elif j > t and ((c.close > z.top) if bull else (c.close < z.bottom)) and \
                any(x.low <= z.top and x.high >= z.bottom for x in candles[t:j]):
            conf = "close back out"
        elif c.low <= z.top and c.high >= z.bottom and m["direction"] == z.direction and \
                (m["close_location"] >= p.rejection_close if bull else m["close_location"] <= 1 - p.rejection_close):
            conf = "rejection candle"
        if conf is None:
            continue
        entry = c.close
        edge = min(z.bottom, min(x.low for x in candles[t:j + 1])) if bull else max(z.top, max(x.high for x in candles[t:j + 1]))
        stop = edge * (1 - p.stop_buffer_pct / 100) if bull else edge * (1 + p.stop_buffer_pct / 100)
        risk = abs(entry - stop)
        tg = _target(z, entry, j, zones, swings, candles)
        rr = abs(tg[0] - entry) / risk if tg and risk > 0 else None
        s = ZoneSetup(visit=len(z.visits), touch_index=t, entry_index=j, entry_ts=c.ts, confirmation=conf, entry=entry,
                      stop=round(stop, 2), target=tg[0] if tg else None, target_source=tg[1] if tg else None,
                      rr=round(rr, 2) if rr is not None else None, meets_rr=rr is not None and rr >= p.min_rr)
        if tg and risk > 0:
            for k in range(j + 1, len(candles)):
                x = candles[k]
                hs = x.low <= stop if bull else x.high >= stop
                ht = x.high >= tg[0] if bull else x.low <= tg[0]
                if hs or ht:  # both in one candle = stopped (conservative)
                    s.outcome, s.outcome_index, s.result_r = ("stopped", k, -1.0) if hs else ("target", k, s.rr)
                    break
        return s
    return None


def analyze_supply_demand(candles: list[Candle], swings: list[Swing], internal_events: list[StructureEvent],
                          obs: list[OrderBlock], p: SupplyDemandParams | None = None) -> list[SdZone]:
    p = p or SupplyDemandParams()
    zones = find_zones(candles, p)
    track(candles, zones, swings, internal_events, obs, p)
    return zones
