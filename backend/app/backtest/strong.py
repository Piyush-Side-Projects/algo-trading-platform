"""What each stock looked like every evening, and the strong stock buys, from Daily candles alone.

Unlike the 7-step calls these need every stock at once (how strong is it against the others, how many stocks are rising),
so the job works them out after the shares are put together. Everything on an evening uses that day's close and earlier
prices only; `ahead` looks forward and is used only to count what happened next, never to buy.

SIGNS: yes / no facts, kept per stock and day as the bits of one number.
ENTRIES: those of setups.py, and these, all with the stop 2 average day-ranges (ATR) under the close:
- lead: one of the strongest 20% of stocks over 3 months closes above its last 20 days' high on 1.5x volume.
- dip: such a stock, rising above its 50-day average, comes back to its 20-day average and closes up from it.
- turn: a stock in the better half of the last month closes back above its 20-day average and its last 5 days' high, on
  more volume than usual. No longer trend needed: this is how a rise starts after a market fall.
- any: any of the three.
- mom: on the first session of each month, the MOM_BUY stocks with the best rise over 6 and 12 months for how much they
  swing (the average of both z-scores, as in NSE's momentum indices). They are held until a later ranking puts them below
  MOM_KEEP; `rank` keeps each stock's place on those evenings. The stop, 20% below, is only for accidents.
- wide: any stock that closes above its last 20 days' high. The widest net, to see what the filters above are worth.
"""
from __future__ import annotations

import math
from bisect import bisect_left
from statistics import fmean, pstdev

from app.backtest import setups

SIGNS = [
    ("rs3", "Among the strongest 20% of stocks over 3 months"),
    ("rs1", "Beat the Nifty 50 over the last month"),
    ("above50", "Price above its 50-day average"),
    ("rising50", "50-day average rising"),
    ("near_high", "Within 10% of its highest price in a year"),
    ("fallen", "20% or more below its highest price in a year"),
    ("new_high", "Closed above its last 20 days' high"),
    ("volume", "Volume 1.5x its average or more"),
    ("quiet", "Daily moves smaller than usual over the last 2 weeks"),
    ("jump", "Rose 5% or more on one of the last 5 days"),
    ("nifty50", "Nifty 50 above its 50-day average"),
    ("breadth", "More than half of all stocks above their 20-day average"),
]
BIT = {k: 1 << i for i, (k, _) in enumerate(SIGNS)}
KNOWN = 1 << len(SIGNS)  # enough candles to read the signs, and enough trading to buy
ENTRIES = ("lead", "dip", "turn", "any", "wide", "mom", *setups.ENTRIES)

MIN_BARS = 64
STOP_ATR, MAX_RISK = 2.0, 0.12
T1_R, FINAL_R = 2, 10
MOM_BUY, MOM_KEEP, MOM_STOP = 10, 20, 0.80
HALF_YEAR, YEAR = 126, 252
UP, DOWN = 1.20, 0.90  # `ahead`: which comes first


def average(xs: list[float], n: int) -> list[float | None]:
    out, run = [], 0.0
    for i, x in enumerate(xs):
        run += x - (xs[i - n] if i >= n else 0.0)
        out.append(run / n if i >= n - 1 else None)
    return out


def true_ranges(h: list[float], lo: list[float], c: list[float]) -> list[float]:
    return [h[0] - lo[0], *(max(h[i], c[i - 1]) - min(lo[i], c[i - 1]) for i in range(1, len(c)))] if c else []


def ahead(h: list[float], lo: list[float], c: list[float], i: int) -> bool | None:
    """Bought at the close of day i: did it rise 20% before it fell 10%? None when neither has happened yet."""
    up, down = c[i] * UP, c[i] * DOWN
    for j in range(i + 1, len(c)):
        if lo[j] <= down:
            return False
        if h[j] >= up:
            return True
    return None


def _ranks(values: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    """day -> stock -> value  =>  day -> stock -> share of the stocks it beats (0 to 1)."""
    out = {}
    for d, row in values.items():
        order = sorted(row.values())
        out[d] = {k: bisect_left(order, v) / max(1, len(order) - 1) for k, v in row.items()}
    return out


def enrich(stocks: dict[str, dict], nifty: dict[str, float]) -> dict[str, int]:
    """Adds `signs` (one number a day) and `strong` (buys per entry, like the signals of a rule set) to every stock.
    Returns the market's own signs per day."""
    m3: dict[str, dict[str, float]] = {}
    m1: dict[str, dict[str, float]] = {}
    over: dict[str, list[int]] = {}
    avg20 = {}
    for k, s in stocks.items():
        c, a = s["c"], average(s["c"], 20)
        avg20[k] = a
        for i, d in enumerate(s["days"]):
            if i >= 63:
                m3.setdefault(d, {})[k] = c[i] / c[i - 63]
            if i >= 21:
                m1.setdefault(d, {})[k] = c[i] / c[i - 21]
            if a[i] is not None:
                n = over.setdefault(d, [0, 0])
                n[0] += c[i] > a[i]
                n[1] += 1
    r3, r1 = _ranks(m3), _ranks(m1)
    nd = sorted(nifty)
    nc = [nifty[d] for d in nd]
    n50 = average(nc, 50)
    month = {d: nc[i] / nc[i - 21] for i, d in enumerate(nd) if i >= 21}
    market = {d: (BIT["breadth"] if n[0] * 2 > n[1] else 0) for d, n in over.items()}
    for i, d in enumerate(nd):
        if d in market and n50[i] is not None and nc[i] > n50[i]:
            market[d] |= BIT["nifty50"]
    for k, s in stocks.items():
        s["signs"], s["strong"] = _read(k, s, avg20[k], r3, r1, m1, month, market)
    _momentum(stocks, nd)
    return market


def _momentum(stocks: dict[str, dict], sessions: list[str]) -> None:
    days = {d for i, d in enumerate(sessions) if i and d[:7] != sessions[i - 1][:7]}
    scores: dict[str, dict[str, tuple[float, float]]] = {}
    for k, s in stocks.items():
        s["rank"], c, thin = {}, s["c"], set(s["thin"])
        for i, d in enumerate(s["days"]):
            if d not in days:
                continue
            s["rank"][d] = 0  # not in the ranking, so not held
            if i < YEAR or d in thin:
                continue
            swing = pstdev([math.log(c[j] / c[j - 1]) for j in range(i - YEAR + 1, i + 1)])
            if swing > 0:
                scores.setdefault(d, {})[k] = ((c[i] / c[i - HALF_YEAR] - 1) / swing, (c[i] / c[i - YEAR] - 1) / swing)
    for d, row in scores.items():
        total = dict.fromkeys(row, 0.0)
        for x in (0, 1):
            values = [v[x] for v in row.values()]
            mean, spread = fmean(values), pstdev(values) or 1.0
            for k, v in row.items():
                total[k] += (v[x] - mean) / spread
        for n, k in enumerate(sorted(total, key=lambda k: (-total[k], k)), 1):
            s = stocks[k]
            s["rank"][d] = n
            if n <= MOM_BUY:
                c = s["c"][s["days"].index(d)]
                s["strong"]["mom"][d] = ["buy", c, round(c * MOM_STOP, 2), None, round(c * (1 + FINAL_R * (1 - MOM_STOP)), 2), d, round(total[k], 3)]


def _read(k: str, s: dict, a20: list, r3: dict, r1: dict, m1: dict, month: dict[str, float], market: dict[str, int]) -> tuple[list[int], dict]:
    days, o, h, lo, c, v = (s[x] for x in ("days", "o", "h", "l", "c", "v"))
    a50, v20 = average(c, 50), average(v, 20)
    tr = true_ranges(h, lo, c)
    atr, atr10, atr50 = average(tr, 14), average(tr, 10), average(tr, 50)
    thin = set(s["thin"])
    signs: list[int] = []
    buys: dict[str, dict] = {e: {} for e in ENTRIES}
    last_high = -99  # the last close above the 20 days before it
    for i, d in enumerate(days):
        if i < MIN_BARS or d not in r3:
            signs.append(0)
            continue
        top, rs = max(h[max(0, i - 249):i + 1]), r3[d][k]
        new_high, vol = c[i] > max(h[i - 20:i]), v[i] / v20[i - 1] if v20[i - 1] else 0.0
        if new_high:
            last_high = i
        rising = a50[i] > a50[i - 10]
        yes = {"rs3": rs >= 0.8, "rs1": d in month and m1[d][k] > month[d], "above50": c[i] > a50[i], "rising50": rising,
               "near_high": c[i] >= 0.9 * top, "fallen": c[i] <= 0.8 * top, "new_high": new_high, "volume": vol >= 1.5,
               "quiet": atr10[i] < 0.75 * atr50[i], "jump": any(c[j] >= 1.05 * c[j - 1] for j in range(i - 4, i + 1))}
        ok = d not in thin
        signs.append(sum(BIT[x] for x, y in yes.items() if y) | market.get(d, 0) | (KNOWN if ok else 0))
        risk = STOP_ATR * atr[i]
        if not ok or risk <= 0 or risk > MAX_RISK * c[i]:
            continue
        up = h[i] > lo[i] and (c[i] - lo[i]) / (h[i] - lo[i]) >= 0.7
        found = []
        if yes["rs3"] and new_high and vol >= 1.5 and up and yes["above50"]:
            found.append("lead")
        if yes["rs3"] and yes["above50"] and rising and i - last_high <= 15 and lo[i] <= a20[i] * 1.01 and c[i] > max(a20[i], c[i - 1], o[i]):
            found.append("dip")
        if r1[d][k] >= 0.5 and c[i - 1] <= a20[i - 1] and c[i] > max(a20[i], *h[i - 5:i]) and vol >= 1.2:
            found.append("turn")
        if found or new_high:
            # the last value ranks the day's buys when there isn't money for all of them
            sig = ["buy", c[i], round(c[i] - risk, 2), round(c[i] + T1_R * risk, 2), round(c[i] + FINAL_R * risk, 2), d, round(rs, 3)]
            for e in (*found, *(["any"] if found else []), *(["wide"] if new_high else [])):
                buys[e][d] = sig
    buys.update(setups.fallen(s, MIN_BARS))
    buys.update(setups.profile_buys(s, atr, MIN_BARS))
    return signs, buys
