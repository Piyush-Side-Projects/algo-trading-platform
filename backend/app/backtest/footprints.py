"""What large buyers may leave behind before a stock rises, read every evening from that day's and earlier prices, volume and
NSE's daily delivery file (jobs/backtest.py stores it).

A PRINT is a yes / no fact. They are looked at only while the stock is still QUIET: closing at most 8% above its lowest close
of the last 20 sessions, so before a rise shows on the chart. lab.py counts what followed each one, on every such evening and
not only on those before a rise, and picks combinations on the first half of the period to check them on the second.

deliv and size compare a stock with itself, because what is normal differs a lot between stocks.
"""
from __future__ import annotations

PRINTS = [
    ("deliv", "More shares taken home: delivery % over 10 days 1.15x its usual"),
    ("bigday", "A quiet day in the last 10 with 3x the usual shares delivered"),
    ("size", "Bigger trades: the average trade over 10 days 1.3x its usual"),
    ("dry", "Volume dried up: the last 10 days under 0.7x the last 50"),
    ("updown", "Up days traded 1.5x as much as down days over 50 days"),
    ("pocket", "An up day in the last 5 with more volume than any down day in the 10 before it"),
    ("tight", "Tight range: the 10-day range among the smallest fifth of the last half year"),
    ("holds", "Did not fall over 20 days while the Nifty 50 did"),
    ("obv", "Volume balance at a 60-day high while the price is not"),
]
BIT = {k: 1 << i for i, (k, _) in enumerate(PRINTS)}
QUIET = 1 << len(PRINTS)
START, NEAR_LOW = 64, 1.08
QUIET_DAY, TIGHT_DAYS = 0.03, 120


def _mean(xs: list[float | None]) -> float | None:
    """None when half or more is missing."""
    known = [x for x in xs if x is not None]
    return sum(known) / len(known) if len(known) * 2 > len(xs) else None


def read(s: dict, nifty: dict[str, float], daily: dict[str, list[float]]) -> list[int]:
    """The prints of every evening as the bits of one number. daily: day -> [delivery %, rupees per trade]."""
    days, h, lo, c, v = (s[x] for x in ("days", "h", "l", "c", "v"))
    percent = [daily[d][0] if d in daily else None for d in days]
    size = [daily[d][1] if d in daily else None for d in days]
    home = [None if p is None else x * p for x, p in zip(v, percent)]
    index = [nifty.get(d) for d in days]
    ranges, obv, out = [], [0.0], [0] * min(START, len(c))
    for i in range(len(c)):
        a = max(0, i - 9)
        ranges.append((max(h[a:i + 1]) - min(lo[a:i + 1])) / c[i])
        if i:
            obv.append(obv[-1] + (v[i] if c[i] > c[i - 1] else -v[i] if c[i] < c[i - 1] else 0.0))
    for i in range(START, len(c)):
        bits = QUIET if c[i] <= NEAR_LOW * min(c[i - 19:i + 1]) else 0
        if not bits:
            out.append(0)
            continue
        yes = set()
        now, usual = _mean(percent[i - 9:i + 1]), _mean(percent[max(0, i - 109):i - 9])
        if now and usual and now >= 1.15 * usual:
            yes.add("deliv")
        now, usual = _mean(size[i - 9:i + 1]), _mean(size[max(0, i - 109):i - 9])
        if now and usual and now >= 1.3 * usual:
            yes.add("size")
        usual = _mean(home[i - 59:i - 9])
        if usual and any(home[j] is not None and home[j] >= 3 * usual and abs(c[j] / c[j - 1] - 1) <= QUIET_DAY for j in range(i - 9, i + 1)):
            yes.add("bigday")
        if sum(v[i - 9:i + 1]) / 10 < 0.7 * sum(v[i - 49:i + 1]) / 50:
            yes.add("dry")
        up = sum(v[j] for j in range(i - 49, i + 1) if c[j] > c[j - 1])
        down = sum(v[j] for j in range(i - 49, i + 1) if c[j] < c[j - 1])
        if up >= 1.5 * down:
            yes.add("updown")
        if any(c[j] > c[j - 1] and v[j] > max((v[k] for k in range(j - 10, j) if c[k] < c[k - 1]), default=v[j]) for j in range(i - 4, i + 1)):
            yes.add("pocket")
        past = sorted(ranges[max(9, i - TIGHT_DAYS + 1):i + 1])
        if ranges[i] <= past[len(past) // 5]:
            yes.add("tight")
        if index[i] and index[i - 20] and index[i] < index[i - 20] and c[i] >= c[i - 20]:
            yes.add("holds")
        if obv[i] >= max(obv[i - 59:i + 1]) and c[i] < max(c[i - 59:i + 1]):
            yes.add("obv")
        out.append(bits | sum(BIT[k] for k in yes))
    return out


def count(bits: int) -> int:
    return (bits & (QUIET - 1)).bit_count()
