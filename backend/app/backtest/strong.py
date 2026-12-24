"""What each stock looked like every evening, and the strong stock buys, from Daily candles alone.

Unlike the 7-step calls these need every stock at once (how strong is it against the others, how many stocks are rising),
so the job works them out after the shares are put together. Everything on an evening uses that day's close and earlier
prices only; `ahead` looks forward and is used only to count what happened next, never to buy.

SIGNS: yes / no facts, kept per stock and day as the bits of one number.
ENTRIES: those of setups.py, and these, all with the stop 2 average day-ranges (ATR) under the close:
- lead: one of the strongest 20% of stocks over 3 months closes above its last 20 days' high on 1.5x volume.
- top: far stricter, for about as many calls as there is money for: one of the strongest 10%, within 10% of its highest
  price in a year, closes above its last 50 days' high for the first time in 20 days, on 1.5x volume.
- high10, base, surge, back20: EARLY ways into a rise, for any stock: a close above its last 10 days' high; the same out of a
  quiet range (moves of the last 2 weeks under 3/4 of the usual); a rise of 4% or more on 2x volume that closes near the
  day's high; a close back above the 20-day average, and above the day before's high, after 5 days under it.
- prints3, held (EARLY too), from the signs of large buyers (footprints.py): 3 of them on one of the last 5 evenings, then a
  close above the last 5 days' high; heavy delivery on a quiet day in a stock that holds up while the Nifty falls.
- wide: any stock that closes above its last 20 days' high. The widest net, to see what the filters above are worth.

MOMENTUM (`ranking`) is worked out for the tested index, not here: on the first session of each month or week, the MOM_BUY
stocks with the best rise over 6 and 12 months for how much they swing (the average of both z-scores, as in NSE's momentum
indices). They are held until a later ranking puts them below MOM_KEEP. With a cash rule everything is sold when the market
is weak on the first session of a week, and the ranking is bought again on the first such session it no longer is. The stop,
20% below, is only for accidents.

A sector is rising when the average stock in it is above its own 50-day line (all prices of the sector as one index) and the
sector did better than half of the others over 3 months.

`against` compares a stock with the Nifty 50 and its sector over the last 20 sessions, for the ways to sell that stay in a stock
which only falls with everything else. A stock without a sector is compared with the Nifty 50 alone.
"""
from __future__ import annotations

import math
from bisect import bisect_left
from datetime import date
from statistics import fmean, pstdev

from app.backtest import footprints, setups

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
    ("sector", "Its sector rising, and stronger than half of the sectors"),
    ("nifty20", "Nifty 50 above its 20-day average"),
]
BIT = {k: 1 << i for i, (k, _) in enumerate(SIGNS)}
KNOWN = 1 << len(SIGNS)  # enough candles to read the signs, and enough trading to buy
EARLY = ("high10", "base", "surge", "back20", "prints3", "held")
HELD = footprints.BIT["bigday"] | footprints.BIT["holds"]
ENTRIES = ("lead", "top", "wide", *EARLY, *setups.ENTRIES)
# facts about a session, kept in the market's number only
WEEK, MONTH, OVER200, OVER50, MOST200 = (KNOWN << n for n in range(1, 6))  # MOST200: at least half of the stocks above their 200-day average
CASH = {"cash200": OVER200, "cash50": OVER50}  # the way to sell -> what has to hold for the money to stay in stocks
BULLISH = OVER200 | OVER50 | BIT["nifty50"]  # all of them: the market in which extra money may go in (lab.py)
LAGS_NIFTY, LAGS_SECTOR, NIFTY_DOWN = (1 << n for n in range(3))  # `against`; down = under its 50-day average
AGAINST_DAYS = 20
WEEKS = 40
MIN_SECTOR = 3  # stocks a sector needs

MIN_BARS = 64
STOP_ATR, MAX_RISK = 2.0, 0.12
# lead, the setup live calls use (calls/breakout.py): strongest share of stocks, days of the high, volume, close in the day's range
LEAD_RS, HIGH_DAYS, LEAD_VOLUME, LEAD_CLOSE = 0.8, 20, 1.5, 0.7
T1_R, FINAL_R = 2, 10
MOM_BUY, MOM_KEEP, MOM_STOP = 10, 20, 0.80
HALF_YEAR, YEAR = 126, 245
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


def enrich(stocks: dict[str, dict], nifty: dict[str, float], sectors: dict[str, str] | None = None,
           daily: dict[str, dict[str, list[float]]] | None = None) -> dict[str, int]:
    """Adds `signs` (one number a day) and `strong` (buys per entry, like the signals of a rule set) to every stock.
    Returns the market's own signs per day. sectors: per entry. daily: per symbol, see footprints.read."""
    m3: dict[str, dict[str, float]] = {}
    m1: dict[str, dict[str, float]] = {}
    over: dict[str, list[int]] = {}
    over50: dict[str, list[int]] = {}
    over200: dict[str, list[int]] = {}
    avg20 = {}
    for k, s in stocks.items():
        c, a, a50, a200 = s["c"], average(s["c"], 20), average(s["c"], 50), average(s["c"], 200)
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
            if a50[i] is not None:
                n = over50.setdefault(d, [0, 0])
                n[0] += c[i] > a50[i]
                n[1] += 1
            if a200[i] is not None:
                n = over200.setdefault(d, [0, 0])
                n[0] += c[i] > a200[i]
                n[1] += 1
    r3 = _ranks(m3)
    nd = sorted(nifty)
    nc = [nifty[d] for d in nd]
    n20, n50, n200 = average(nc, 20), average(nc, 50), average(nc, 200)
    month = {d: nc[i] / nc[i - 21] for i, d in enumerate(nd) if i >= 21}
    market = {d: (BIT["breadth"] if n[0] * 2 > n[1] else 0) for d, n in over.items()}
    for i, d in enumerate(nd):
        if d in market and n50[i] is not None and nc[i] > n50[i]:
            market[d] |= BIT["nifty50"]
        if d not in market:
            continue
        if n20[i] is not None and nc[i] > n20[i]:
            market[d] |= BIT["nifty20"]
        if i and d[:7] != nd[i - 1][:7]:
            market[d] |= MONTH
        if i and date.fromisoformat(d).isocalendar()[:2] != date.fromisoformat(nd[i - 1]).isocalendar()[:2]:
            market[d] |= WEEK
        if n200[i] is not None and nc[i] > n200[i]:
            market[d] |= OVER200
        if d in over50 and over50[d][0] * 2 > over50[d][1]:
            market[d] |= OVER50
        if d in over200 and over200[d][0] * 2 >= over200[d][1]:
            market[d] |= MOST200
    rising, moves = _sectors(stocks, sectors or {})
    index = index_moves(nifty)
    for k, s in stocks.items():
        s["sector"] = (sectors or {}).get(k, "")
        s["prints"] = footprints.read(s, nifty, (daily or {}).get(s["symbol"], {}))
        s["signs"], s["strong"] = _read(k, s, avg20[k], r3, m1, month, market, rising.get((sectors or {}).get(k, ""), set()))
        s["score"] = _scores(s, market)
        s["weeks"] = weeks_under(s["days"], s["c"])
        s["against"] = against(s, index, moves.get((sectors or {}).get(k, ""), {}))
    return market


def index_moves(nifty: dict[str, float]) -> dict[str, tuple[float, bool]]:
    """Day -> (the Nifty 50's change over AGAINST_DAYS, under its 50-day average)."""
    days = sorted(nifty)
    c = [nifty[d] for d in days]
    return {d: (c[i] / c[i - AGAINST_DAYS], c[i] < a) for i, (d, a) in enumerate(zip(days, average(c, 50))) if a is not None}


def against(s: dict, index: dict[str, tuple[float, bool]], sector: dict[str, float]) -> list[int]:
    """`sector`: day -> its change over AGAINST_DAYS; without one the Nifty 50 stands in for it."""
    out = [0] * min(AGAINST_DAYS, len(s["c"]))
    for i in range(AGAINST_DAYS, len(s["c"])):
        nifty = index.get(s["days"][i])
        if nifty is None:
            out.append(0)
            continue
        own, group = s["c"][i] / s["c"][i - AGAINST_DAYS], sector.get(s["days"][i], nifty[0])
        out.append((own < nifty[0]) * LAGS_NIFTY | (own < group) * LAGS_SECTOR | nifty[1] * NIFTY_DOWN)
    return out


def weeks_under(days: list[str], closes: list[float]) -> dict[str, bool]:
    """Last session of every finished week -> closed under its 40-week average. Weeks without enough prices before them are left out."""
    week = [date.fromisoformat(d).isocalendar()[:2] for d in days]
    ends = [i for i in range(len(days)) if (week[i] != week[i + 1] if i + 1 < len(days) else date.fromisoformat(days[i]).weekday() == 4)]
    return {days[i]: closes[i] < sum(closes[j] for j in ends[n + 1 - WEEKS:n + 1]) / WEEKS for n, i in enumerate(ends) if n + 1 >= WEEKS}


def _sectors(stocks: dict[str, dict], sectors: dict[str, str]) -> tuple[dict[str, set[str]], dict[str, dict[str, float]]]:
    """sector -> the days it was rising, and sector -> day -> change over AGAINST_DAYS."""
    moves: dict[str, dict[str, list[float]]] = {}
    for k, s in stocks.items():
        if sectors.get(k):
            for i in range(1, len(s["c"])):
                moves.setdefault(sectors[k], {}).setdefault(s["days"][i], []).append(s["c"][i] / s["c"][i - 1] - 1)
    above: dict[str, set[str]] = {}
    changes: dict[str, dict[str, float]] = {}
    m3: dict[str, dict[str, float]] = {}
    for name, by_day in moves.items():
        days = sorted(d for d, x in by_day.items() if len(x) >= MIN_SECTOR)
        level, v = [], 1.0
        for d in days:
            v *= 1 + fmean(by_day[d])
            level.append(v)
        a50 = average(level, 50)
        above[name] = {d for i, d in enumerate(days) if a50[i] is not None and level[i] > a50[i]}
        changes[name] = {days[i]: level[i] / level[i - AGAINST_DAYS] for i in range(AGAINST_DAYS, len(days))}
        for i in range(63, len(days)):
            m3.setdefault(days[i], {})[name] = level[i] / level[i - 63]
    out: dict[str, set[str]] = {name: set() for name in moves}
    for d, row in _ranks(m3).items():
        for name, beats in row.items():
            if beats >= 0.5 and d in above[name]:
                out[name].add(d)
    return out, changes


def _scores(s: dict, market: dict[str, int]) -> dict[str, list[float]]:
    """Ranking day -> the 6 and 12 month rise for how much the stock swings."""
    out, c, thin = {}, s["c"], set(s["thin"])
    for i in range(YEAR, len(c)):
        d = s["days"][i]
        if d in thin or not market.get(d, 0) & (WEEK | MONTH):
            continue
        swing = pstdev([math.log(c[j] / c[j - 1]) for j in range(i - YEAR + 1, i + 1)])
        if swing > 0:
            out[d] = [(c[i] / c[i - HALF_YEAR] - 1) / swing, (c[i] / c[i - YEAR] - 1) / swing]
    return out


def ranking(stocks: list[dict], market: dict[str, int], weekly: bool, cash: int = 0) -> list[dict]:
    """The stocks with the momentum buys as `signals`, and `rank` = each one's place among them on the evenings that decide
    (0 = not ranked, -1 = the cash rule sells). cash: one of CASH."""
    out = [{**s, "signals": {}, "setups": {}, "rank": {}} for s in stocks]
    waiting = False  # in cash
    for d, m in sorted(market.items()):
        if not m & (WEEK | MONTH):
            continue
        if cash and not m & cash:
            waiting = True
            for s in out:
                s["rank"][d] = -1
            continue
        if not waiting and not m & (WEEK if weekly else MONTH):
            continue
        waiting = False
        rows = [(s, s["score"][d]) for s in out if d in s["score"]]
        for s in out:
            s["rank"][d] = 0
        if not rows:
            continue
        total = [0.0] * len(rows)
        for x in (0, 1):
            values = [v[x] for _, v in rows]
            mean, spread = fmean(values), pstdev(values) or 1.0
            total = [t + (v - mean) / spread for t, v in zip(total, values)]
        for n, (z, (s, _)) in enumerate(sorted(zip(total, rows), key=lambda y: (-y[0], y[1][0]["symbol"])), 1):
            s["rank"][d] = n
            if n <= MOM_BUY:
                c = s["c"][bisect_left(s["days"], d)]
                s["signals"][d] = ["buy", c, round(c * MOM_STOP, 2), None, round(c * (1 + FINAL_R * (1 - MOM_STOP)), 2), d, round(z, 3)]
    return out


def _read(k: str, s: dict, a20: list, r3: dict, m1: dict, month: dict[str, float], market: dict[str, int], sector: set[str]) -> tuple[list[int], dict]:
    days, h, lo, c, v = (s[x] for x in ("days", "h", "l", "c", "v"))
    a50, v20 = average(c, 50), average(v, 20)
    tr = true_ranges(h, lo, c)
    atr, atr10, atr50 = average(tr, 14), average(tr, 10), average(tr, 50)
    thin = set(s["thin"])
    signs: list[int] = []
    buys: dict[str, dict] = {e: {} for e in ENTRIES}
    last_high = -99  # the last close above the 50 days before it
    for i, d in enumerate(days):
        if i < MIN_BARS or d not in r3:
            signs.append(0)
            continue
        top, rs = max(h[max(0, i - 249):i + 1]), r3[d][k]
        new_high, vol = c[i] > max(h[i - HIGH_DAYS:i]), v[i] / v20[i - 1] if v20[i - 1] else 0.0
        fresh = c[i] > max(h[i - 50:i])
        first, last_high = fresh and i - last_high > 20, i if fresh else last_high
        rising = a50[i] > a50[i - 10]
        yes = {"rs3": rs >= LEAD_RS, "rs1": d in month and m1[d][k] > month[d], "above50": c[i] > a50[i], "rising50": rising,
               "near_high": c[i] >= 0.9 * top, "fallen": c[i] <= 0.8 * top, "new_high": new_high, "volume": vol >= LEAD_VOLUME,
               "quiet": atr10[i] < 0.75 * atr50[i], "jump": any(c[j] >= 1.05 * c[j - 1] for j in range(i - 4, i + 1)), "sector": d in sector}
        ok = d not in thin
        signs.append(sum(BIT[x] for x, y in yes.items() if y) | market.get(d, 0) & (KNOWN - 1) | (KNOWN if ok else 0))
        risk = STOP_ATR * atr[i]
        if not ok or risk <= 0 or risk > MAX_RISK * c[i]:
            continue
        up = h[i] > lo[i] and (c[i] - lo[i]) / (h[i] - lo[i]) >= LEAD_CLOSE
        found = []
        if yes["rs3"] and new_high and yes["volume"] and up and yes["above50"]:
            found.append("lead")
        if rs >= 0.9 and first and yes["near_high"] and vol >= 1.5 and up:
            found.append("top")
        if new_high:
            found.append("wide")
        if c[i] > max(h[i - 10:i]):
            found += ["high10", "base"] if yes["quiet"] else ["high10"]
        if c[i] >= 1.04 * c[i - 1] and vol >= 2 and up:
            found.append("surge")
        if c[i] > max(a20[i], h[i - 1]) and all(c[j] < a20[j] for j in range(i - 5, i)):
            found.append("back20")
        if c[i] > max(h[i - 5:i]):
            if max(footprints.count(x) for x in s["prints"][i - 4:i + 1]) >= 3:
                found.append("prints3")
        if s["prints"][i] & HELD == HELD and not any(x & HELD == HELD for x in s["prints"][i - 5:i]):
            found.append("held")
        if found:
            # the last value ranks the day's buys when there isn't money for all of them
            sig = ["buy", c[i], round(c[i] - risk, 2), round(c[i] + T1_R * risk, 2), round(c[i] + FINAL_R * risk, 2), d, round(rs, 3)]
            for e in found:
                buys[e][d] = sig
    buys.update(setups.bottoms(s, MIN_BARS))
    return signs, buys
