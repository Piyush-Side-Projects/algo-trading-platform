"""Buys that need one stock's Daily candles only: fallen stocks that show a sign of a bottom.

Every evening is read with the candles up to then. A buy is [action, price, stop, T1, goal, setup day], like the calls of a
rule set; the goal is what the "goal" way to sell (rules.EXITS) waits for: the last high.

FALLEN: the lowest price since the highest price of the last YEAR sessions is 20% or more under it. Every sign needs that low
to be at most NEAR sessions old or the price still close to it: the stop is just under it, and a buy with more than MAX_RISK to
the stop is left out. So nothing is bought after a large part of the recovery.

- bounce: a new lowest price, then a close 5% above it. The plain dip buy, to compare the others with.
- rsi: the 14-day RSI closes back above 30.
- div: a new lowest price while the RSI is higher than at the low before, then a close above the day before's high.
- vp: price comes down to a level where much was traded in the last PROFILE_DAYS sessions, then the same kind of close.
  Daily candles don't show the price of each trade, so a day's volume is spread evenly from its low to its high, in 1% steps.
- vol: a new low on twice the usual volume that closes in the upper half of the day, or a rise of 3% or more on 1.5x volume.
- two, three: that many different signs of the last four within SPAN sessions, on the evening the last one comes.
"""
from __future__ import annotations

import math

SIGNALS = ("rsi", "div", "vp", "vol")
ENTRIES = ("bounce", *SIGNALS, "two", "three")
FALLEN, TURNED_UP = 0.80, 1.05
YEAR, PROFILE_DAYS, STEP = 250, 250, math.log(1.01)
NEAR, SPAN, AGAIN = 10, 5, 10  # AGAIN: the same sign counts again only after this many sessions
MAX_RISK, T1_R = 0.12, 2
UNDER = 0.995  # the stop, of the low


def buy(day: str, close: float, stop: float, goal: float) -> list | None:
    """None when the stop is too far away or the goal is not above the price."""
    risk = close - stop
    if risk <= 0 or risk > MAX_RISK * close or goal <= close:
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


def rsi(c: list[float], n: int = 14) -> list[float | None]:
    """Wilder's RSI."""
    out: list[float | None] = [None] * len(c)
    up = down = 0.0
    for i in range(1, len(c)):
        move = c[i] - c[i - 1]
        if i <= n:
            up, down = up + max(move, 0) / n, down + max(-move, 0) / n
        else:
            up, down = (up * (n - 1) + max(move, 0)) / n, (down * (n - 1) + max(-move, 0)) / n
        if i >= n:
            out[i] = 100.0 if down == 0 else 100 - 100 / (1 + up / down)
    return out


class Profile:
    """Volume traded per 1% price step over the last PROFILE_DAYS sessions."""

    def __init__(self) -> None:
        self.at: dict[int, float] = {}

    def add(self, low: float, high: float, volume: float, sign: int = 1) -> None:
        if volume <= 0 or low <= 0:
            return
        a, b = math.floor(math.log(low) / STEP), math.floor(math.log(high) / STEP)
        part = sign * volume / (b - a + 1)
        for k in range(a, b + 1):
            self.at[k] = max(0.0, self.at.get(k, 0.0) + part)

    def busy(self, price: float) -> float | None:
        """The busiest level within 2% of the price: more volume than its neighbours 4 to 6% away on either side, and 1.5x the
        average of all levels. None when there is none."""
        used = [v for v in self.at.values() if v > 0]
        if not used:
            return None
        k = math.floor(math.log(price) / STEP)
        best = max(range(k - 2, k + 3), key=lambda x: self.at.get(x, 0.0))
        v = self.at.get(best, 0.0)
        beside = [sum(self.at.get(best + s * x, 0.0) for x in (4, 5, 6)) / 3 for s in (-1, 1)]
        return math.exp((best + 0.5) * STEP) if v >= 1.5 * sum(used) / len(used) and v > max(beside) else None


def bottoms(s: dict, start: int) -> dict[str, dict[str, list]]:
    days, h, lo, c, v = (s[x] for x in ("days", "h", "l", "c", "v"))
    out: dict[str, dict[str, list]] = {e: {} for e in ENTRIES}
    thin, strength, profile = set(s["thin"]), [50.0 if x is None else x for x in rsi(c)], Profile()
    turned = {i for i, *_ in dips(h, lo, c)}
    last = dict.fromkeys(ENTRIES, -99)
    at_low: list[tuple[int, float, float]] = []  # lowest prices of this fall: (day, price, RSI)
    peak_day = 0
    for i, d in enumerate(days):
        if h[i] >= h[peak_day]:
            peak_day, at_low = i, []
        elif peak_day <= i - YEAR:  # the highest price is too old: the next one counts
            peak_day = max(range(i - YEAR + 1, i + 1), key=lambda j: h[j])
            at_low = []
            for j in range(peak_day + 1, i):
                if lo[j] < (at_low[-1][1] if at_low else math.inf):
                    at_low.append((j, lo[j], strength[j]))
        new_low = i > peak_day and lo[i] < (at_low[-1][1] if at_low else math.inf)
        if new_low:
            at_low.append((i, lo[i], strength[i]))
        if i >= start and at_low and at_low[-1][1] <= h[peak_day] * FALLEN:
            low_day, low, low_rsi = at_low[-1]
            up = c[i] > h[i - 1]
            usual = sum(v[i - 20:i]) / 20
            found = []
            if i in turned:
                found.append("bounce")
            if strength[i] > 30 >= strength[i - 1]:
                found.append("rsi")
            before = [x for x in at_low if x[0] <= low_day - 5]
            if up and i - low_day <= SPAN and before and low_rsi >= before[-1][2] + 3:
                found.append("div")
            if up and i - low_day <= SPAN and profile.busy(low):
                found.append("vp")
            if usual and (new_low and v[i] >= 2 * usual and c[i] >= (h[i] + lo[i]) / 2
                          or c[i] >= 1.03 * c[i - 1] and v[i] >= 1.5 * usual and i - low_day <= NEAR):
                found.append("vol")
            signs = sum(i - (i if e in found else last[e]) < SPAN for e in SIGNALS)
            if any(e in SIGNALS for e in found):
                found += [name for name, n in (("two", 2), ("three", 3)) if signs >= n]
            sig = buy(d, c[i], low * UNDER, h[peak_day]) if found and d not in thin else None
            for e in found:
                if sig and i - last[e] >= AGAIN:
                    out[e][d] = sig
                last[e] = i
        profile.add(lo[i], h[i], v[i])
        if i >= PROFILE_DAYS:
            profile.add(lo[i - PROFILE_DAYS], h[i - PROFILE_DAYS], v[i - PROFILE_DAYS], -1)
    return out
