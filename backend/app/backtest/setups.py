"""Buys that need one stock's Daily candles only: fallen stocks after several dips.

Every evening is read with the candles up to then. A buy is [action, price, stop, T1, goal, setup day], like the calls of a
rule set; the goal is what the "goal" way to sell (rules.EXITS) waits for.

FALLEN: the stock is 20% or more below its last high. A dip is a new lowest price since that high, followed by a close 5%
above it; the next dip needs a lower low. The buy comes on that close, for the 3rd or 5th dip, with the stop just under
the dip and the last high as the goal.
"""
from __future__ import annotations

import math

DIPS = (3, 5)
ENTRIES = ("dip3", "dip5")
FALLEN, TURNED_UP = 0.80, 1.05
MAX_RISK, T1_R = 0.12, 2


def buy(day: str, close: float, stop: float, goal: float) -> list | None:
    """None when the stop is too far away or the goal is not above the price."""
    risk = close - stop
    if risk <= 0 or risk > MAX_RISK * close:
        return None
    if goal <= close:
        return None
    t1 = close + T1_R * risk
    return ["buy", close, round(stop, 2), round(t1, 2) if t1 < goal else None, round(goal, 2), day]


def dips(h: list[float], lo: list[float], c: list[float]) -> list[tuple[int, int, float, float]]:
    """(day index it turned up, which dip since the last high, its low, that high), oldest first."""
    out = []
    peak, low, n, waiting = 0.0, math.inf, 0, False
    for i in range(len(c)):
        if h[i] >= peak:
            peak, low, n, waiting = h[i], math.inf, 0, False
            continue
        if lo[i] < low:
            low, waiting = lo[i], True
        if waiting and low <= peak * 0.9 and c[i] >= low * TURNED_UP:
            n, waiting = n + 1, False
            out.append((i, n, low, peak))
    return out


def fallen(s: dict, start: int) -> dict[str, dict[str, list]]:
    out: dict[str, dict[str, list]] = {f"dip{n}": {} for n in DIPS}
    thin = set(s["thin"])
    for i, n, low, peak in dips(s["h"], s["l"], s["c"]):
        d = s["days"][i]
        if n in DIPS and i >= start and low <= peak * FALLEN and d not in thin and (sig := buy(d, s["c"][i], low * 0.995, peak)):
            out[f"dip{n}"][d] = sig
    return out
