"""Buys that need one stock's Daily candles only: fallen stocks after several dips, and the volume profile alone.

Every evening is read with the candles up to then. A buy is [action, price, stop, T1, goal, setup day], like the calls of a
rule set; the goal is what the "goal" way to sell (rules.EXITS) waits for.

FALLEN: the stock is 20% or more below its last high. A dip is a new lowest price since that high, followed by a close 5%
above it; the next dip needs a lower low. The buy comes on that close, for the 3rd, 4th or 5th dip, with the stop just under
the dip and the last high as the goal.

VOLUME PROFILE: how much was traded at each price over the last PROFILE_DAYS sessions, before the evening's own candle. Daily
candles don't show the price of each trade, so a day's volume is spread evenly from its low to its high, in steps of 1%.
POC = the price with the most volume. Value area = the prices around it that hold 70% of the volume.
- va_low: price fell under the value area in the last 5 days and closes back inside. Stop under that fall, goal the top of the area.
- poc: price has stayed above the POC for 5 days, touches it and closes above it on an up day. Goal the top of the area.
- va_high: closes above the top of the value area on 1.2x volume. The goal is far (10x the risk): nothing was traded much above.
"""
from __future__ import annotations

import math

DIPS = (3, 4, 5)
ENTRIES = ("dip3", "dip4", "dip5", "va_low", "poc", "va_high")
FALLEN, TURNED_UP = 0.80, 1.05
PROFILE_DAYS, VALUE_AREA = 120, 0.70
STEP = math.log(1.01)
STOP_ATR, MAX_RISK = 2.0, 0.12
T1_R, FAR_R = 2, 10


def buy(day: str, close: float, stop: float, goal: float | None) -> list | None:
    """None when the stop is too far away or the goal is not above the price."""
    risk = close - stop
    if risk <= 0 or risk > MAX_RISK * close:
        return None
    goal = close + FAR_R * risk if goal is None else goal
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


def _levels(at: dict[int, float]) -> tuple[float, float, float]:
    """(bottom of the value area, POC, top of the value area) of the volume per price step."""
    poc = max(at, key=lambda k: (at[k], -k))
    a = b = poc
    held, need = at[poc], VALUE_AREA * sum(at.values())
    first, last = min(at), max(at)
    while held < need and (a > first or b < last):
        down, up = at.get(a - 1, 0.0) if a > first else -1.0, at.get(b + 1, 0.0) if b < last else -1.0
        if up >= down:
            b, held = b + 1, held + up
        else:
            a, held = a - 1, held + down
    return math.exp(a * STEP), math.exp((poc + 0.5) * STEP), math.exp((b + 1) * STEP)


def profile_buys(s: dict, atr: list[float | None], start: int) -> dict[str, dict[str, list]]:
    days, o, h, lo, c, v = (s[x] for x in ("days", "o", "h", "l", "c", "v"))
    out: dict[str, dict[str, list]] = {"va_low": {}, "poc": {}, "va_high": {}}
    thin = set(s["thin"])
    at: dict[int, float] = {}

    def put(i: int, sign: int) -> None:
        a, b = math.floor(math.log(lo[i]) / STEP), math.floor(math.log(h[i]) / STEP)
        part = v[i] / (b - a + 1)
        for k in range(a, b + 1):
            at[k] = at.get(k, 0.0) + sign * part
            if at[k] <= 1e-6 * v[i]:
                at.pop(k)

    for i, d in enumerate(days):
        if i >= max(start, PROFILE_DAYS) and d not in thin and at:
            bottom, poc, top = _levels(at)
            under, average = min(lo[i - 4:i + 1]), sum(v[i - 20:i]) / 20
            if under < bottom and c[i - 1] <= bottom < c[i] < top:
                _add(out["va_low"], d, buy(d, c[i], under * 0.995, top))
            if min(lo[i - 5:i]) > poc >= lo[i] and c[i] > max(poc, o[i]) and c[i] < top:
                _add(out["poc"], d, buy(d, c[i], c[i] - STOP_ATR * atr[i], top))
            if c[i - 1] <= top < c[i] and v[i] >= 1.2 * average:
                _add(out["va_high"], d, buy(d, c[i], c[i] - STOP_ATR * atr[i], None))
        if v[i] > 0 and lo[i] > 0:
            put(i, 1)
        if i >= PROFILE_DAYS and v[i - PROFILE_DAYS] > 0 and lo[i - PROFILE_DAYS] > 0:
            put(i - PROFILE_DAYS, -1)
    return out


def _add(kept: dict[str, list], d: str, sig: list | None) -> None:
    if sig:
        kept[d] = sig
