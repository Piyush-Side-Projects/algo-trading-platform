"""The big rises in a test period, and what each rule set did about them.

A rally is a rise of at least RISE from a low, before any fall of FALL from its highest price. For each one:
- bought: a buy call filled between the low and the top (fills as in simulate.py, without the account's cash and
  limits), and how much of the rise was already over at that price;
- otherwise why not: the order never filled, the first step that stopped the setup that got furthest, too little trading
  for the filters, or no dip below a key level at all, so there was nothing to check.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.calls.sizing import MIN_RR

RISE, FALL = 0.20, 0.10
BEFORE = 5  # sessions before the low in which a setup still belongs to the rally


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
        action, price, stop, _, final, _ = sig
        o, low = s["o"][i + 1], s["l"][i + 1]
        if o <= stop:
            continue
        if action == "buy":
            if (final - o) / (o - stop) >= min_rr:
                return i + 1, o
        elif o <= price or low <= price:
            return i + 1, min(o, price)
    return None


def read(s: dict, signals: dict[str, list], setups: dict[str, list], r: Rally, dips: bool = True, min_rr: float = MIN_RR) -> tuple[str, str | None, float | None]:
    """(outcome code, the day bought, % of the rise already over at the buy). `dips`: the rule set needs a dip first."""
    got = filled(s, signals, r, min_rr)
    if got:
        i, price = got
        return "bought", s["days"][i], round(min(100.0, max(0.0, (price - r.low) / (r.high - r.low) * 100)), 0)
    days = s["days"][max(0, r.lo - BEFORE):r.hi + 1]
    if any(d in signals for d in days):
        return "unfilled", None, None
    seen = [setups[d] for d in days if d in setups]
    if seen:
        best = max(seen, key=lambda x: x[0])
        return best[1] or "unfilled", None, None
    thin = set(s.get("thin", ()))
    if sum(d in thin for d in days) * 2 > len(days):
        return "thin", None, None
    return ("no_dip" if dips else "no_breakout"), None, None
