"""Could the losing trades have been avoided? What the usual indicators said on the evening of every buy call of the live setup,
and what skipping calls by them would have done (lab.py, for the job's log).

An indicator that parts winners from losers in the past is easy to find by trying enough of them. So:
- `learned`: the third of the calls to skip is chosen on one half of the period and judged only on the other one, both ways round;
- `usual`: the settings everybody uses (RSI over 70 and so on), which were not chosen on these prices;
- each filter also runs in the narrower indexes, and with the evening's calls in a random order;
- `luck_pct`: how often skipping as many calls at random, in each half, parts bad calls from good ones as well as the filter.
  With this many filters tried, a few below 5% are expected even if none of them works.
Everything is read from prices up to that evening.
"""
from __future__ import annotations

import random
from bisect import bisect_left
from datetime import date
from statistics import fmean, median, pstdev

from pydantic import BaseModel

from app.backtest.report import SLIPPAGE_PCT, views_of
from app.backtest.rules import RuleSet
from app.backtest.setups import rsi
from app.backtest.simulate import RiskParams, simulate
from app.backtest.strong import average, true_ranges
from app.backtest.volume_test import RECENT, Profile

ALONE = 1_000_000  # each call bought by itself with this much, so that whole shares don't matter
DRAWS = 300
TRIES = 20
ORDERS = 100  # random orders of the evening's calls that each order is measured against
FIRST = {  # which of an evening's calls gets the money first when there isn't enough for all: the ones with the most of this, or with -1 the least
    "Closest to the 1-year high first": ("year_high", -1), "Farthest from the 1-year high first": ("year_high", 1),
    "Highest MACD first": ("macd", 1), "Highest weekly RSI first": ("rsi_week", 1),
}
LABELS = {
    "rsi14": "RSI, 14 days", "rsi_week": "RSI, 14 weeks", "stoch": "Stochastic %K, 14 days", "boll": "Place in the Bollinger Bands (0 lower, 1 upper)",
    "boll_width": "Width of the Bollinger Bands, % of price", "squeeze": "Bollinger width against its last 120 days (0 to 1)", "macd": "MACD histogram, % of price", "adx": "ADX, 14 days",
    "dma20": "% above the 20 DMA", "dma50": "% above the 50 DMA", "dma200": "% above the 200 DMA", "wma20": "% above the 20-day WMA", "wma50": "% above the 50-day WMA",
    "slope50": "50 DMA, % change in 20 days", "range": "Average day's range, 14 days, % of price", "volume": "Volume against 20 days", "day": "Rise on the day, %",
    "close": "Close in the day's range (0 low, 1 high)", "run20": "Rise over 20 days, %", "run63": "Rise over 3 months, %", "low20": "% above the 20-day low",
    "year_high": "% under the 1-year high", "year_place": "Place in the 1-year range (0 low, 100 high; over 50 = premium)", "busiest": "% above the busiest price of 120 days (volume profile)",
    "stop": "Distance to the stop-loss, %", "nifty50": "Nifty 50, % above its 50 DMA", "nifty20": "Nifty 50, rise over 20 days, %", "nifty_rsi": "Nifty 50, RSI 14 days",
}
USUAL = {
    "RSI over 70": ("rsi14", 70.0, True), "RSI over 80": ("rsi14", 80.0, True), "Weekly RSI over 70": ("rsi_week", 70.0, True), "Stochastic over 80": ("stoch", 80.0, True),
    "Close over the upper Bollinger Band": ("boll", 1.0, True), "MACD under its signal line": ("macd", 0.0, False), "ADX under 20": ("adx", 20.0, False), "ADX under 25": ("adx", 25.0, False),
    "Under the 200 DMA": ("dma200", 0.0, False), "50 DMA falling": ("slope50", 0.0, False), "Over 10% above the 20 DMA": ("dma20", 10.0, True), "Over 20% above the 50 DMA": ("dma50", 20.0, True),
    "Volume under twice the usual": ("volume", 2.0, False), "Stop-loss over 10% away": ("stop", 10.0, True), "Nifty 50 RSI over 70": ("nifty_rsi", 70.0, True),
}


class Split(BaseModel):
    """The calls in three equal groups by one indicator, low to high. R = profit after costs / money at risk, each call alone."""
    key: str
    winners: list[float | None]  # the middle value of the winning and of the losing calls, 1st half then 2nd half
    losers: list[float | None]
    r: list[list[float | None]]  # average R of the low, middle and high third, in each half
    won: list[list[float | None]]


class Filter(BaseModel):
    label: str
    skipped: int  # calls of the whole period
    losers: int
    winners: int
    r: float | None  # average R of the skipped calls
    luck_pct: float | None  # see above
    best: int  # how many of the 10 best calls it skips
    first_half_pct: float
    second_half_pct: float
    return_pct: float
    max_drawdown_pct: float | None
    random_pct: float | None
    trades: int


class Order(BaseModel):
    label: str
    first_half_pct: float
    second_half_pct: float
    return_pct: float
    max_drawdown_pct: float
    trades: int
    beats_pct: list[int]  # the share of random orders it beats: 1st half, 2nd half, whole period


class Losses(BaseModel):
    calls: int = 0
    won_pct: float | None = None
    average_r: float | None = None
    splits: list[Split] = []
    live: Filter | None = None
    learned: list[Filter] = []  # each half's result comes from the limit chosen on the other half
    usual: list[Filter] = []
    orders: list[Order] = []  # the same calls, another one bought first; none is skipped


def ema(xs: list[float], n: int) -> list[float]:
    out: list[float] = []
    for x in xs:
        out.append(x if not out else out[-1] + (x - out[-1]) * 2 / (n + 1))
    return out


def wma(c: list[float], i: int, n: int) -> float | None:
    """The average that counts the last day n times and the first one once."""
    return sum((k + 1) * x for k, x in enumerate(c[i - n + 1:i + 1])) / (n * (n + 1) / 2) if i >= n - 1 else None


def adx(h: list[float], lo: list[float], c: list[float], n: int = 14) -> list[float | None]:
    """Wilder's ADX: how strong a trend is, whichever way it goes."""
    tr = true_ranges(h, lo, c)
    out, a, b, t, dx, last = [None] * len(c), 0.0, 0.0, 0.0, [], None
    for i in range(1, len(c)):
        up, down = h[i] - h[i - 1], lo[i - 1] - lo[i]
        x, y = up if up > down and up > 0 else 0.0, down if down > up and down > 0 else 0.0
        a, b, t = (a + x, b + y, t + tr[i]) if i <= n else (a - a / n + x, b - b / n + y, t - t / n + tr[i])
        if i < n:
            continue
        d = 100 * abs(a - b) / (a + b) if a + b else 0.0
        if last is None:
            dx.append(d)
            last = fmean(dx) if len(dx) == n else None
        else:
            last = (last * (n - 1) + d) / n
        out[i] = last
    return out


def _weekly_rsi(days: list[str], c: list[float], i: int) -> float | None:
    ends: dict[tuple, float] = {}
    for d, x in zip(days[max(0, i - 260):i + 1], c[max(0, i - 260):i + 1]):
        ends[date.fromisoformat(d).isocalendar()[:2]] = x  # the week of the call as far as it is known
    return rsi(list(ends.values()))[-1] if len(ends) > 15 else None


def indicators(s: dict, wanted: dict[str, list], nifty: dict[str, float]) -> dict[str, dict[str, float | None]]:
    """evening -> key of LABELS -> value. wanted: evening -> its call."""
    if not wanted:
        return {}
    h, lo, c, v = (s[x] for x in "hlcv")
    a20, a50, a200, v20, r14, strength = average(c, 20), average(c, 50), average(c, 200), average(v, 20), rsi(c), adx(h, lo, c)
    line = [a - b for a, b in zip(ema(c, 12), ema(c, 26))]
    gap = [a - b for a, b in zip(line, ema(line, 9))]
    tr = true_ranges(h, lo, c)
    known = sorted(nifty)
    nc = [nifty[d] for d in known]
    n50, nr = average(nc, 50), rsi(nc)
    width = lambda j: pstdev(c[j - 19:j + 1]) * 400 / a20[j] if j >= 19 else None
    over = lambda x, base: (x / base - 1) * 100 if base else None
    out = {}
    for d, call in wanted.items():
        i = bisect_left(s["days"], d)
        if i < 60:
            continue
        low14, high14, w = min(lo[i - 13:i + 1]), max(h[i - 13:i + 1]), width(i)
        past = [width(j) for j in range(max(19, i - 119), i + 1)]
        k = bisect_left(known, d)
        k = k if k < len(known) and known[k] == d else None
        year, bottom = max(h[max(0, i - 249):i + 1]), min(lo[max(0, i - 249):i + 1])
        out[d] = {
            "rsi14": r14[i], "rsi_week": _weekly_rsi(s["days"], c, i), "stoch": 100 * (c[i] - low14) / (high14 - low14) if high14 > low14 else None,
            "boll": (c[i] - a20[i]) / (a20[i] * w / 100) + 0.5 if w else None, "boll_width": w, "squeeze": sum(x < w for x in past) / len(past),
            "macd": gap[i] / c[i] * 100, "adx": strength[i], "dma20": over(c[i], a20[i]), "dma50": over(c[i], a50[i]), "dma200": over(c[i], a200[i]),
            "wma20": over(c[i], wma(c, i, 20)), "wma50": over(c[i], wma(c, i, 50)), "slope50": over(a50[i], a50[i - 20]) if a50[i - 20] else None,
            "range": fmean(tr[i - 13:i + 1]) / c[i] * 100, "volume": v[i] / v20[i] if v20[i] else None, "day": over(c[i], c[i - 1]),
            "close": (c[i] - lo[i]) / (h[i] - lo[i]) if h[i] > lo[i] else None, "run20": over(c[i], c[i - 20]), "run63": over(c[i], c[i - 63]) if i >= 63 else None,
            "low20": over(c[i], min(lo[i - 19:i + 1])), "year_high": (1 - c[i] / year) * 100,
            "year_place": 100 * (c[i] - bottom) / (year - bottom) if year > bottom else None, "busiest": over(c[i], Profile(h, lo, v, max(0, i - RECENT + 1), i).poc),
            "stop": (1 - call[2] / call[1]) * 100,
            "nifty50": over(nc[k], n50[k]) if k is not None else None, "nifty20": over(nc[k], nc[k - 20]) if k is not None and k >= 20 else None, "nifty_rsi": nr[k] if k is not None else None,
        }
    return out


def _alone(view: dict, d: str, days: list[str], p: RiskParams, rule: RuleSet) -> float | None:
    """R of one call bought by itself, sold by the rules or at the last close. None when it isn't bought."""
    r = simulate([{**view, "signals": {d: view["signals"][d]}}], days[bisect_left(days, d):], ALONE, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
    return next(((t.gross(r.marks.get(t.symbol, 0.0)) - t.charges.total) / (t.shares * (t.entry - t.stop0)) for t in r.trades if t.entry > t.stop0), None)


def _worst_third(calls: list[tuple[float, float]]) -> tuple[float, bool] | None:
    """(limit, skip the calls above it) of the low or the high third with the lower average R. calls: (value, R)."""
    if len(calls) < 30:
        return None
    calls = sorted(calls)
    n = len(calls) // 3
    low, high = fmean(r for _, r in calls[:n]), fmean(r for _, r in calls[-n:])
    return (calls[n][0], False) if low < high else (calls[-n - 1][0], True)


def _skips(value: float | None, limit: float, above: bool) -> bool:
    return value is not None and (value > limit if above else value < limit)


def losses(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], nifty: dict[str, float], rule: RuleSet, tries: int = TRIES) -> Losses:
    views, mid = views_of(stocks, rule, days[0], market), days[len(days) // 2]
    if None in views or not nifty:
        return Losses()
    read, result = {}, {}  # (symbol, evening) -> indicators, R
    for v in views:
        signals = {d: x for d, x in v["signals"].items() if days[0] <= d}
        for d, row in indicators(v, signals, nifty).items():
            if (r := _alone(v, d, days, p, rule)) is not None:
                read[v["symbol"], d], result[v["symbol"], d] = row, r
    if len(result) < 60:
        return Losses(calls=len(result))
    halves = [[k for k in result if (k[1] >= mid) == late] for late in (False, True)]
    best = set(sorted(result, key=result.get, reverse=True)[:10])
    mean = lambda xs: round(fmean(xs), 2) if xs else None

    def values(skip: set[tuple[str, str]], tries: int) -> tuple[list[float], int, float | None]:
        left = [{**v, "signals": {d: x for d, x in v["signals"].items() if (v["symbol"], d) not in skip}} for v in views]
        run = lambda vs: simulate(vs, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
        r, rnd = run(left), random.Random(1)
        luck = [run([{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in left]).curve[-1][1] for _ in range(tries)]
        return [x for _, x in r.curve], len(r.trades), round((median(luck) / amount - 1) * 100, 1) if luck else None

    def lucky(skip: set) -> float | None:
        """A filter counts for as much as in its weaker half: the average R of the calls it keeps, less that of the calls it skips."""
        rnd, parts = random.Random(3), [([result[k] for k in h if k in skip], [result[k] for k in h if k not in skip]) for h in halves]
        if not all(a and b for a, b in parts):
            return None
        apart = lambda out, total, n, m: (total - out) / m - out / n
        real = min(fmean(b) - fmean(a) for a, b in parts)
        sizes = [(a + b, sum(a) + sum(b), len(a), len(b)) for a, b in parts]
        as_good = sum(min(apart(sum(rnd.sample(every, n)), total, n, m) for every, total, n, m in sizes) >= real for _ in range(DRAWS))
        return round(100 * as_good / DRAWS, 1)

    def tried(label: str, skip: set[tuple[str, str]], tries: int = tries) -> Filter:
        curve, trades, luck = values(skip, tries)
        half, peak, fall = curve[len(days) // 2 - 1], amount, 0.0
        for x in curve:
            peak = max(peak, x)
            fall = min(fall, x / peak - 1)
        return Filter(label=label, skipped=len(skip), losers=sum(result[k] <= 0 for k in skip), winners=sum(result[k] > 0 for k in skip), r=mean([result[k] for k in skip]), luck_pct=lucky(skip), best=len(best & skip),
                      first_half_pct=round((half / amount - 1) * 100, 1), second_half_pct=round((curve[-1] / half - 1) * 100, 1), return_pct=round((curve[-1] / amount - 1) * 100, 1),
                      max_drawdown_pct=round(fall * 100, 1), random_pct=luck, trades=trades)

    def learn(value: dict) -> tuple[list[str], set] | None:
        """The calls each half skips by the limit of the other half."""
        words, skip = [], set()
        for here, other in ((0, 1), (1, 0)):
            got = _worst_third([(value[k], result[k]) for k in halves[other] if value.get(k) is not None])
            if got is None:
                return None
            words.append(f"{'over' if got[1] else 'under'} {got[0]:.4g}")
            skip |= {k for k in halves[here] if _skips(value.get(k), *got)}
        return words, skip

    out = Losses(calls=len(result), won_pct=round(100 * sum(r > 0 for r in result.values()) / len(result), 1), average_r=mean(list(result.values())))
    out.live = tried("Live setup", set())
    for key in LABELS:
        value = {k: row[key] for k, row in read.items() if row[key] is not None}
        ordered = sorted(value.values())
        if len(ordered) < 60:
            continue
        cuts = ordered[len(ordered) // 3], ordered[2 * len(ordered) // 3]
        third = lambda x: (x >= cuts[0]) + (x >= cuts[1])
        groups = [[[result[k] for k in h if k in value and third(value[k]) == t] for t in range(3)] for h in halves]
        typical = lambda won: [round(median(xs), 2) if (xs := [value[k] for k in h if k in value and (result[k] > 0) == won]) else None for h in halves]
        out.splits.append(Split(key=key, winners=typical(True), losers=typical(False), r=[[mean(g) for g in h] for h in groups],
                                won=[[round(100 * sum(x > 0 for x in g) / len(g)) if g else None for g in h] for h in groups]))
        if learned := learn(value):
            out.learned.append(tried(f"{key} {' / '.join(learned[0])}", learned[1]))
    for label, (key, limit, above) in USUAL.items():
        out.usual.append(tried(label, {k for k, row in read.items() if _skips(row[key], limit, above)}))
    out.orders = orders(views, days, amount, p, rule, read, ORDERS)
    return out


def orders(views: list[dict], days: list[str], amount: float, p: RiskParams, rule: RuleSet, read: dict[tuple[str, str], dict], draws: int) -> list[Order]:
    def run(first) -> tuple[float, float, float, float, int]:
        """1st half, 2nd half, whole period, deepest fall, trades."""
        vs = views if first is None else [{**v, "signals": {d: [*x[:6], first(v["symbol"], d)] for d, x in v["signals"].items()}} for v in views]
        r = simulate(vs, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
        curve = [x for _, x in r.curve]
        half, peak, fall = curve[len(days) // 2 - 1], amount, 0.0
        for x in curve:
            peak = max(peak, x)
            fall = min(fall, x / peak - 1)
        return half / amount - 1, curve[-1] / half - 1, curve[-1] / amount - 1, fall, len(r.trades)

    def by(key: str, sign: int):
        def first(symbol: str, d: str) -> float:
            row = read.get((symbol, d))
            return float("-inf") if row is None or row[key] is None else sign * row[key]  # not known for this call: bought last
        return first

    rnd = random.Random(5)
    chance = [run(lambda *_: rnd.random()) for _ in range(draws)]
    out = []
    for label, first in {"Live order": None, **{k: by(*f) for k, f in FIRST.items()}}.items():
        got = run(first)
        out.append(Order(label=label, first_half_pct=round(got[0] * 100, 1), second_half_pct=round(got[1] * 100, 1), return_pct=round(got[2] * 100, 1), max_drawdown_pct=round(got[3] * 100, 1), trades=got[4],
                         beats_pct=[round(100 * sum(got[i] > c[i] for c in chance) / len(chance)) if chance else 0 for i in range(3)]))
    return out
