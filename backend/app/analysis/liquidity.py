"""Liquidity pools and sweeps.

Pools are levels where resting orders cluster:

* Buy-side liquidity (BSL): just above a swing high (buy stops of short sellers).
* Sell-side liquidity (SSL): just below a swing low (sell stops of long traders).
* Equal highs / equal lows: two or more swing highs (lows) within `equal_tolerance_pct`
  of each other. They merge into one denser pool at the outermost price.
* Round numbers: psychological levels on a price-dependent step (display only: price
  crosses them all the time, so they are not used for sweep detection).

A pool exists from the candle its swing is confirmed (no look-ahead) until a candle
trades beyond it by more than the equal tolerance. That candle is classified:

* sweep: long wick beyond the pool and a strong close back on the other side
  (the signature of an institution filling against the stops);
* tapped: traded beyond and closed back inside, without the long wick / strong close;
* broken: closed beyond the pool (the orders were run, not swept).

After a sweep, the same window as the CHoCH snap-back check (`snapback_candles`)
decides whether the rejection held (no close back beyond the pool) or price broke
through anyway.

The source gives no numbers, so every threshold is an editable default.
"""
from __future__ import annotations

import math
from datetime import datetime

from pydantic import BaseModel, Field

from app.analysis.structure import Swing
from app.analysis.volume import VolumeTag
from app.core.models import Candle


class LiquidityParams(BaseModel):
    equal_tolerance_pct: float = Field(0.1, ge=0, le=5, description=(
        "Equal highs/lows: swing prices within this % of each other count as equal (0.1 = 0.1%)."))
    min_touches: int = Field(2, ge=2, le=10, description=(
        "Equal highs/lows: at least this many swings at the same level."))
    sweep_wick_pct: float = Field(0.4, ge=0, le=1, description=(
        "Sweep: the wick on the swept side is at least this share of the candle's range."))
    sweep_close_location: float = Field(0.5, ge=0, le=1, description=(
        "Sweep: strong opposite close, e.g. 0.5 = a sell-side sweep closes in the upper half of its range."))
    round_step: float = Field(0, ge=0, le=100000, description=(
        "Round-number step in rupees. 0 = by price (₹10 under ₹500, ₹50 under ₹1,000, ₹100 under ₹5,000, ₹500 above)."))
    round_count: int = Field(3, ge=0, le=10, description=(
        "Round numbers to show above and below the last price."))


def auto_round_step(price: float) -> float:
    if price < 100:
        return 5
    if price < 500:
        return 10
    if price < 1000:
        return 50
    if price < 5000:
        return 100
    if price < 20000:
        return 500
    return 1000


class Pool(BaseModel):
    id: int
    side: str  # "buy_side" (above highs) | "sell_side" (below lows)
    kind: str  # "swing" | "equal"
    level: float
    swing_indexes: list[int]
    touches: int
    significance: str  # highest swing level in the pool: minor / intermediate / major
    start_index: int  # first candle the pool is known (its last swing confirmed)
    start_ts: datetime
    status: str  # "active" | "swept" | "tapped" | "broken" | "merged"
    end_index: int | None = None  # candle that took (or merged) the pool
    end_ts: datetime | None = None
    merged_into: int | None = None


class Sweep(BaseModel):
    index: int
    ts: datetime
    side: str  # side of the pool that was taken
    direction: str  # "bullish" after a sell-side sweep, "bearish" after a buy-side sweep
    pool_id: int
    pool_kind: str
    level: float
    extreme: float  # how far the wick went (low for sell-side, high for buy-side)
    wick_pct: float
    close_location: float  # 0 = closed at the low, 1 = at the high
    touches: int
    status: str  # "pending" | "held" | "broke_through"
    resolved_index: int | None = None
    note: str
    volume: VolumeTag | None = None  #


class RoundLevel(BaseModel):
    price: float
    side: str  # "above" | "below" the last close


class LiquidityResult(BaseModel):
    pools: list[Pool]
    sweeps: list[Sweep]
    round_step: float
    round_levels: list[RoundLevel]


_RANK = {"minor": 0, "intermediate": 1, "major": 2}


def round_levels(last: float, step: float, count: int) -> list[RoundLevel]:
    if count <= 0 or step <= 0:
        return []
    below = math.floor(last / step) * step
    above = below + step
    out = [RoundLevel(price=round(below - k * step, 2), side="below") for k in range(count)]
    out += [RoundLevel(price=round(above + k * step, 2), side="above") for k in range(count)]
    return sorted((r for r in out if r.price > 0), key=lambda r: r.price)


def analyze_liquidity(candles: list[Candle], swings: list[Swing], p: LiquidityParams | None = None,
                      snapback_candles: int = 3) -> LiquidityResult:
    p = p or LiquidityParams()
    by_confirm: dict[int, list[Swing]] = {}
    for s in swings:
        by_confirm.setdefault(s.confirmed_index, []).append(s)
    swing_by_index = {(s.index, s.kind): s for s in swings}

    pools: list[Pool] = []
    active: list[Pool] = []
    sweeps: list[Sweep] = []
    tol = p.equal_tolerance_pct / 100

    for t, c in enumerate(candles):
        # 1. Pools taken by this candle (only pools known before it).
        for pool in list(active):
            if pool.start_index >= t:
                continue
            buy = pool.side == "buy_side"
            # Beyond the tolerance band, so a new equal high doesn't "take" the one it matches.
            if not (c.high > pool.level * (1 + tol) if buy else c.low < pool.level * (1 - tol)):
                continue
            active = [q for q in active if q is not pool]
            pool.end_index, pool.end_ts = t, c.ts
            rng = c.high - c.low
            close_loc = (c.close - c.low) / rng if rng > 0 else 0.5
            wick = (c.high - max(c.open, c.close)) if buy else (min(c.open, c.close) - c.low)
            wick_pct = wick / rng if rng > 0 else 0.0
            closed_beyond = c.close > pool.level if buy else c.close < pool.level
            if closed_beyond:
                pool.status = "broken"
                continue
            strong_close = close_loc <= 1 - p.sweep_close_location if buy else close_loc >= p.sweep_close_location
            pool.status = "swept" if wick_pct >= p.sweep_wick_pct and strong_close else "tapped"
            if pool.status == "swept":
                name = ("equal highs" if buy else "equal lows") if pool.kind == "equal" else (
                    "swing high" if buy else "swing low")
                sweeps.append(Sweep(
                    index=t, ts=c.ts, side=pool.side, direction="bearish" if buy else "bullish",
                    pool_id=pool.id, pool_kind=pool.kind, level=pool.level,
                    extreme=c.high if buy else c.low, wick_pct=round(wick_pct, 3),
                    close_location=round(close_loc, 3), touches=pool.touches, status="pending",
                    note=(f"Swept buy-side liquidity above the {name}: long upper wick, closed back below."
                          if buy else
                          f"Swept sell-side liquidity below the {name}: long lower wick, closed back above.")))

        # 2. Swings confirmed at this close become pools; merge equal highs / lows.
        for s in by_confirm.get(t, []):
            side = "buy_side" if s.kind == "high" else "sell_side"
            peers = [q for q in active if q.side == side and abs(q.level - s.price) <= tol * s.price]
            members = sorted({s.index, *(i for q in peers for i in q.swing_indexes)})
            mem_swings = [swing_by_index[(i, s.kind)] for i in members]
            level = max(m.price for m in mem_swings) if side == "buy_side" else min(m.price for m in mem_swings)
            sig = max((m.level for m in mem_swings), key=lambda lv: _RANK[lv])
            pool = Pool(id=len(pools), side=side, kind="equal" if len(members) >= p.min_touches else "swing",
                        level=level, swing_indexes=members, touches=len(members), significance=sig,
                        start_index=t, start_ts=c.ts, status="active")
            for q in peers:
                active = [x for x in active if x is not q]
                q.status, q.end_index, q.end_ts, q.merged_into = "merged", t, c.ts, pool.id
            pools.append(pool)
            active.append(pool)

    # 3. Did each sweep's rejection hold? Same window as the CHoCH snap-back check.
    for sw in sweeps:
        after = candles[sw.index + 1:sw.index + 1 + snapback_candles]
        beyond = next((sw.index + 1 + k for k, x in enumerate(after)
                       if (x.close > sw.level if sw.side == "buy_side" else x.close < sw.level)), None)
        if beyond is not None:
            sw.status, sw.resolved_index = "broke_through", beyond
        elif len(after) == snapback_candles:
            sw.status, sw.resolved_index = "held", sw.index + snapback_candles

    last = candles[-1].close if candles else 0
    step = p.round_step or auto_round_step(last)
    return LiquidityResult(pools=pools, sweeps=sweeps, round_step=step,
                           round_levels=round_levels(last, step, p.round_count))
