"""The big rises in a test period, and whether a rule set bought into them (lab.py).

A rally is a rise of at least RISE from a low, before any fall of FALL from its highest price. It counts as
bought when a buy call filled between the low and the top (fills as in simulate.py, without the account's cash and limits).
"""
from __future__ import annotations

from dataclasses import dataclass

from app.calls.sizing import MIN_RR

RISE, FALL = 0.20, 0.10


@dataclass
class Rally:
    lo: int
    hi: int
    low: float
    high: float
    running: bool  # not yet followed by a fall of FALL


def find(h: list[float], lo: list[float]) -> list[Rally]:
    out: list[Rally] = []
    if not h:
        return out
    a = b = 0  # the low and the highest point since
    for i in range(1, len(h)):
        big = h[b] >= lo[a] * (1 + RISE) and b > a
        if big and lo[i] <= h[b] * (1 - FALL):
            out.append(Rally(a, b, lo[a], h[b], False))
            a = b = i
        elif not big and (lo[i] < lo[a] or (b > a and lo[i] <= h[b] * (1 - FALL))):
            a = b = i
        elif b == a or h[i] > h[b]:
            b = i
    if b > a and h[b] >= lo[a] * (1 + RISE):
        out.append(Rally(a, b, lo[a], h[b], True))
    return out


def filled(s: dict, signals: dict[str, list], r: Rally, min_rr: float = MIN_RR) -> tuple[int, float] | None:
    """The first buy call of the rally that filled: (day index, price)."""
    for i in range(r.lo, r.hi):
        sig = signals.get(s["days"][i])
        if not sig:
            continue
        action, price, stop, _, final = sig[:5]
        o, low = s["o"][i + 1], s["l"][i + 1]
        if o <= stop:
            continue
        if action == "buy":
            if (final - o) / (o - stop) >= min_rr:
                return i + 1, o
        elif o <= price or low <= price:
            return i + 1, min(o, price)
    return None
