"""Management call for an open position from before the breakout rules (calls/breakout.py): bought on a 7-step call, or adopted
from Kite. It keeps the plan it was opened with, read from the chart.

The plan comes from the entry call: entry, structural stop, T1 (partial) and the final target, managed on the entry
timeframe. Walking the candles from the entry candle to now gives the stop and the state the plan says the trade
should be in. Comparing that with the shares actually held gives the call:

* stop hit (price traded through the system stop): exit
* final target hit: exit the rest
* opposing CHoCH on the entry timeframe (structure turned against the trade): exit, the idea is invalid
* T1 hit: book the partial, and the stop goes to breakeven
* after T1, every BOS in favour trails the stop below the newest confirmed higher low (plus a small buffer)
* otherwise hold, with the stop where the plan has it

Stops only move toward profit. The app does not place or modify orders: each call says what to do on Kite.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Literal, Sequence

from pydantic import BaseModel

from app.core.models import Candle
from app.risk.management import TradePlan

Action = Literal["hold", "book_partial", "move_stop", "exit", "no_plan"]


class PositionCall(BaseModel):
    symbol: str
    quantity: int  # shares held now
    entry_quantity: int  # shares bought on entry
    avg_price: float
    ltp: float
    open_r: float | None  # unrealised result in R (of the risk at entry)
    plan_id: str | None = None
    entry: float | None = None
    stop: float | None = None  # the stop the chart says is in force now
    initial_stop: float | None = None
    t1: float | None = None
    target: float | None = None
    t1_hit: bool = False
    action: Action
    headline: str  # the call in one line: "Move stop to 2,512.40 on Kite"
    detail: str  # why, from the chart
    book_quantity: int | None = None  # shares to sell for this call (partial or exit)
    exit_reason: str | None = None  # one of risk/management.VALID_EXITS, for the journal
    as_of: datetime | None = None  # close of the candle the call was read on
    adopted: bool = False  # a holding from before the app, managed from the day it was taken over
    kite_avg_price: float | None = None  # Kite's average buy price of an adopted holding
    rule: Literal["strong", "notice", "breakout", "multibagger", "old"] | None = None  # the live setup and its notices (picks/exits.py), the breakout rules before it (calls/breakout.py), held for the long run (growth/hold.py), or managed by the plan below
    average: float | None = None  # the average it is sold under: 50 days for a breakout, 40 weeks for a multibagger


def _fmt(x: float) -> str:
    return f"{x:,.2f}"


def entry_index(candles: Sequence[Candle], opened_at: datetime) -> int:
    """The candle the trade was filled in: the last one that opened at or before the fill."""
    k = 0
    for i, c in enumerate(candles):
        if c.ts <= opened_at:
            k = i
    return k


def manage_position(plan: TradePlan, candles: Sequence[Candle], k0: int, held: int, entry_qty: int, avg_price: float, ltp: float,
                    swings: Sequence = (), events: Sequence = (), trail_buffer_pct: float = 0.05) -> PositionCall:
    """Replay the plan from candle k0 (the entry candle) and turn the chart state into one call. Long trades only:
    NSE cash delivery cannot be shorted overnight."""
    entry, stop0 = plan.entry, plan.stop
    t1 = plan.targets[0].price if len(plan.targets) > 1 else None
    final = plan.targets[-1].price
    partial_pct = plan.targets[0].close_pct if t1 is not None else 0
    risk = (avg_price - stop0) * entry_qty if entry_qty else 0
    open_r = round((ltp - avg_price) * held / risk, 2) if risk > 0 else None
    base = dict(symbol=plan.symbol, quantity=held, entry_quantity=entry_qty, avg_price=avg_price, ltp=ltp, open_r=open_r,
                plan_id=plan.id, entry=entry, initial_stop=stop0, t1=t1, target=final, rule="old")
    stop, t1_hit, moved_on, why = stop0, False, None, None
    hit_px = None
    for k in range(k0 + 1, len(candles)):
        c = candles[k]
        if c.low <= stop:
            why, hit_px = "stop", stop
            break
        if c.high >= final:
            why, hit_px = "target", final
            break
        if t1 is not None and not t1_hit and c.high >= t1:
            t1_hit = True
            if entry > stop:
                stop, moved_on = entry, c.ts
        if any(e.kind == "CHoCH" and e.index == k and e.direction == "bearish" for e in events):
            why, hit_px = "opposing_choch", c.close
            break
        if t1_hit and any(e.kind == "BOS" and e.index == k and e.direction == "bullish" for e in events):
            lows = [s for s in swings if s.kind == "low" and s.index > k0 and s.confirmed_index <= k]
            if lows:
                s = max(lows, key=lambda x: x.confirmed_index)
                new = round(s.price * (1 - trail_buffer_pct / 100), 2)
                if new > stop:
                    stop, moved_on = new, c.ts
    as_of = candles[-1].ts if candles else None
    out = dict(base, stop=stop, t1_hit=t1_hit, as_of=as_of)
    if why == "stop":
        return PositionCall(**out, action="exit", headline=f"Exit {held} shares: stop {_fmt(stop)} was hit",
                            detail=f"Price traded through the stop at {_fmt(hit_px)}. Close the rest at market on Kite.",
                            book_quantity=held, exit_reason="stop")
    if why == "target":
        return PositionCall(**out, action="exit", headline=f"Exit {held} shares: final target {_fmt(final)} reached",
                            detail="The plan's last target traded. Book the rest.", book_quantity=held, exit_reason="target")
    if why == "opposing_choch":
        return PositionCall(**out, action="exit", headline=f"Exit {held} shares: structure turned bearish",
                            detail=f"A bearish CHoCH closed at {_fmt(hit_px)} on {plan.rules.timeframe}: the reason for the trade is gone.",
                            book_quantity=held, exit_reason="opposing_choch")
    if t1_hit and held >= entry_qty and partial_pct:
        n = min(held, int(math.floor(entry_qty * partial_pct / 100)))
        if n > 0:
            return PositionCall(**out, action="book_partial", headline=f"Book {n} shares at T1, move stop to {_fmt(stop)}",
                                detail=f"T1 {_fmt(t1)} traded. Sell {partial_pct:g}% and set the stop-loss to {'breakeven' if stop == entry else _fmt(stop)} on Kite.",
                                book_quantity=n, exit_reason="target")
    if stop > stop0:
        what = "breakeven" if stop == entry else "below the latest higher low"
        return PositionCall(**out, action="move_stop", headline=f"Stop at {_fmt(stop)} ({what})",
                            detail=f"Raised on {moved_on:%d %b} from {_fmt(stop0)}. Make sure the stop-loss on Kite is at {_fmt(stop)}.")
    return PositionCall(**out, action="hold", headline=f"Hold. Stop {_fmt(stop)}",
                        detail=(f"T1 {_fmt(t1)}, target {_fmt(final)}. " if t1 is not None else f"Target {_fmt(final)}. ")
                        + "No structure change against the trade.")


def untracked_call(symbol: str, held: int, avg_price: float, ltp: float) -> PositionCall:
    """A position on Kite with no system plan (bought without a call, or a holding the app could not adopt)."""
    return PositionCall(symbol=symbol, quantity=held, entry_quantity=held, avg_price=avg_price, ltp=ltp, open_r=None,
                        action="no_plan", headline="No system call for this position",
                        detail="It was not bought on a call, or the chart has no swing low under the price to put a stop below, "
                               "so there is no plan to manage it by. Keep your own stop on Kite.")
