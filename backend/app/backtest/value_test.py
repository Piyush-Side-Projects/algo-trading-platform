"""Does buying good companies cheaply and selling them dear work, alone or next to the live setup? (lab.py, for the job's log)

Everything a past evening uses was public by then: a year's results count from KNOWN_AFTER days after the first day of its last
month (75 days after its end; the law gives companies 60). P/E = today's share count x that evening's price (adjusted for splits)
/ the profit of the last known year. Shares issued since make a past P/E look a little too high.

- good: a profit, sales and profit not lower than the year before, and at least half of the profit came in as cash (not asked of
  lenders, whose loans count as cash going out).
- cheap: a P/E under the middle one of its sector.
- low: 20% or more under its 1-year high, in the lowest third of its 1-year range.
- turned: was low in the last 60 sessions, closes above its 50-day average, and is still in the lower half of that range.

BASKETS hold the 10 first of a monthly ranking, a tenth of the money each, until a stock drops below 20th place, without a stop.
The others also buy a tenth each, with a stop STOP under the price, and are sold at the top of the 1-year range at the buy ("high")
or three quarters up it ("dear"), or when new results are no longer good. `avg50` sells under the 50-day average instead.

Guards: both halves of the period, the same rules without the results ("fallen", "turned"), baskets of random stocks, and each
evening's calls in a random order. What no guard here can catch: only today's index members are known, so stocks that fell and never
came back are missing. That flatters every row that buys fallen stocks, so compare those rows with each other.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from statistics import fmean, median

from pydantic import BaseModel

from app.backtest.report import SLIPPAGE_PCT, views_of
from app.backtest.rules import RuleSet
from app.backtest.simulate import Result, RiskParams, simulate
from app.backtest.strong import KNOWN, average
from app.report.report import max_drawdown_pct

KNOWN_AFTER, TOO_OLD = 105, 500  # days after the first day of a year's last month
CASH_SHARE = 0.5
YEAR, FALLEN, LOWEST, HALF, RECENT, AGAIN = 250, 0.80, 1 / 3, 0.5, 60, 20
MIN_SECTOR = 5  # companies with a P/E; a smaller sector is compared with all
STOP, NO_STOP, DEAR = 0.25, 0.99, 0.75
SLOTS, LISTED, TRIES = 10, 20, 20  # LISTED: simulate.py sells below 20th place (MOM_KEEP)
AHEAD = (60, 120, 250)  # sessions
MIN_CASES = 10
BASKETS = {"cheap": "The 10 lowest P/Es", "good": "The lowest P/Es of good companies", "goodup": "The same, above their 200-day average"}
SETUPS = {"sale": "Good, cheap and low, on the first session of a month", "saleturned": "Good, cheap and turned",
          "fallen": "Low, whatever its results", "turned": "Turned, whatever its results"}
WAYS = [("sale", "high"), ("sale", "dear"), ("saleturned", "high"), ("saleturned", "dear"), ("saleturned", "avg50"), ("fallen", "high"), ("turned", "high"), ("turned", "avg50")]
GROUPS = ("cheap fifth", "dear fifth", "good", "good and cheap", *SETUPS)


class MoneyRow(BaseModel):
    key: str
    trades: int
    won_pct: float | None
    return_pct: float
    first_half_pct: float
    second_half_pct: float
    max_drawdown_pct: float | None
    random_pct: float | None = None  # the middle of `tries` runs with each evening's calls in a random order


class Ahead(BaseModel):
    """What a group of stocks did after the evening it was picked, against all stocks from the same evening."""
    group: str
    half: int
    sessions: int
    cases: int
    rose_pct: float | None  # on average
    more_pct: float | None  # than all stocks, on average
    beat_pct: float | None  # how many did better than the middle stock


class Pick(BaseModel):
    symbol: str
    pe: float
    sector_pe: float
    under_high_pct: float
    turned: bool


class Value(BaseModel):
    covered: str = ""  # stocks with results, of all
    ahead: list[Ahead] = []
    money: list[MoneyRow] = []
    joined: list[MoneyRow] = []  # half of the money in the live setup, half in one of these
    picks: list[Pick] = []  # good, cheap and low or turned on the last evening


class Reader:
    """One stock. What it says about evening i uses prices and results known on evening i only.
    s["value"]: {"shares", "sector", "lender", "years": [[first day of the year's last month, sales, profit, cash or None], ...]}"""

    def __init__(self, s: dict) -> None:
        self.s, self.days, self.c = s, s["days"], s["c"]
        x = s.get("value") or {}
        self.sector, self.lender, shares = x.get("sector") or "", bool(x.get("lender")), x.get("shares")
        self.years = sorted(x.get("years") or [])
        self.from_ = [(date.fromisoformat(y[0]) + timedelta(days=KNOWN_AFTER)).isoformat() for y in self.years]
        self.until = [(date.fromisoformat(y[0]) + timedelta(days=TOO_OLD)).isoformat() for y in self.years]
        ok = [self._good(n) for n in range(len(self.years))]
        a50, a200 = average(self.c, 50), average(self.c, 200)
        n = len(self.c)
        self.pe: list[float | None] = [None] * n
        self.good, self.bad, self.low, self.turned, self.up = ([False] * n for _ in range(5))
        self.top, self.bottom = [0.0] * n, [0.0] * n
        last_low = last_turn = -YEAR
        for i, d in enumerate(self.days):
            k = sum(f <= d for f in self.from_) - 1
            if k >= 0 and d <= self.until[k]:
                profit = self.years[k][2]
                self.good[i], self.bad[i] = ok[k] is True, ok[k] is False
                if shares and profit > 0:
                    self.pe[i] = shares * self.c[i] / 1e7 / profit
            if i < YEAR - 1 or not s["signs"][i] & KNOWN:
                continue
            a = i - YEAR + 1
            top, bottom = max(s["h"][a:i + 1]), min(s["l"][a:i + 1])
            self.top[i], self.bottom[i] = top, bottom
            place = (self.c[i] - bottom) / (top - bottom) if top > bottom else 1.0
            self.up[i] = self.c[i] > a200[i]
            if self.c[i] <= FALLEN * top and place < LOWEST:
                self.low[i], last_low = True, i
            if self.c[i] > a50[i] and self.c[i - 1] <= a50[i - 1] and place < HALF and i - last_low <= RECENT and i - last_turn > AGAIN:
                self.turned[i], last_turn = True, i

    def _good(self, n: int) -> bool | None:
        """None when it can't be said."""
        if n == 0 or not 330 < (date.fromisoformat(self.years[n][0]) - date.fromisoformat(self.years[n - 1][0])).days < 400:
            return None
        (_, sales0, profit0, _), (_, sales, profit, cash) = self.years[n - 1:n + 1]
        if profit <= 0 or profit < profit0 or sales < sales0:
            return False
        if self.lender:
            return True
        return None if cash is None else cash >= CASH_SHARE * profit

    def readable(self, i: int) -> bool:
        return self.top[i] > 0


class Market:
    """All stocks of an index next to each other."""

    def __init__(self, stocks: list[dict]) -> None:
        self.readers = {s["symbol"]: Reader(s) for s in stocks}
        self.at = {k: {d: i for i, d in enumerate(r.days)} for k, r in self.readers.items()}
        self._middle: dict[str, dict[str, float]] = {}
        self._after: dict[tuple[str, int], tuple[float, float]] = {}

    def on(self, d: str) -> list[tuple[str, Reader, int]]:
        return [(k, r, i) for k, r in self.readers.items() if (i := self.at[k].get(d)) is not None and r.readable(i)]

    def middle_pe(self, d: str, sector: str) -> float | None:
        """The middle P/E of a sector that evening; of all stocks for a small sector."""
        if d not in self._middle:
            of: dict[str, list[float]] = {"": []}
            for r, i in ((r, i) for k, r in self.readers.items() if (i := self.at[k].get(d)) is not None and r.pe[i]):
                of[""].append(r.pe[i])
                if r.sector:
                    of.setdefault(r.sector, []).append(r.pe[i])
            self._middle[d] = {k: median(v) for k, v in of.items() if len(v) >= MIN_SECTOR}
        row = self._middle[d]
        return row.get(sector, row.get(""))

    def discount(self, r: Reader, i: int) -> float | None:
        """P/E against the middle of its sector: 0.6 = 40% cheaper."""
        middle = self.middle_pe(r.days[i], r.sector) if r.pe[i] else None
        return r.pe[i] / middle if middle else None

    def sale(self, r: Reader, i: int) -> bool:
        x = self.discount(r, i) if r.good[i] else None
        return x is not None and x < 1

    def after(self, d: str, n: int) -> tuple[float, float] | None:
        """(average, middle) rise of all stocks over the n sessions after d."""
        if (d, n) not in self._after:
            moves = [r.c[i + n] / r.c[i] - 1 for _, r, i in self.on(d) if i + n < len(r.c)]
            self._after[d, n] = (fmean(moves), median(moves)) if moves else (0.0, 0.0)
        return self._after[d, n]


def months(days: list[str]) -> list[str]:
    """The first session of each month."""
    return [b for a, b in zip(["", *days], days) if a[:7] != b[:7]]


def events(m: Market, days: list[str]) -> dict[str, list[tuple[str, int]]]:
    """group -> (symbol, day index) of every pick."""
    out: dict[str, list[tuple[str, int]]] = {g: [] for g in GROUPS}
    for d in months(days):
        here = m.on(d)
        ranked = sorted((x for x in here if x[1].pe[x[2]]), key=lambda x: x[1].pe[x[2]])
        fifth = len(ranked) // 5
        for g, xs in (("cheap fifth", ranked[:fifth]), ("dear fifth", ranked[-fifth:] if fifth else [])):
            out[g] += [(k, i) for k, _, i in xs]
        for k, r, i in here:
            sale = m.sale(r, i)
            for g, yes in (("good", r.good[i]), ("good and cheap", sale), ("fallen", r.low[i]), ("sale", sale and r.low[i])):
                if yes:
                    out[g].append((k, i))
    span = set(days)
    for k, r in m.readers.items():
        for i, d in enumerate(r.days):
            if r.turned[i] and d in span:
                out["turned"].append((k, i))
                if m.sale(r, i):
                    out["saleturned"].append((k, i))
    return out


def _ahead(m: Market, found: dict[str, list[tuple[str, int]]], days: list[str]) -> list[Ahead]:
    mid, out = days[len(days) // 2], []
    for g, picks in found.items():
        for n in AHEAD:
            halves: tuple[list, list] = ([], [])
            for k, i in picks:
                r = m.readers[k]
                if i + n < len(r.c):
                    mean, middle = m.after(r.days[i], n)
                    rose = r.c[i + n] / r.c[i] - 1
                    halves[r.days[i] >= mid].append((rose, rose - mean, rose > middle))
            for h, rows in enumerate(halves):
                if len(rows) >= MIN_CASES:
                    out.append(Ahead(group=g, half=h + 1, sessions=n, cases=len(rows), rose_pct=round(100 * fmean(x[0] for x in rows), 1),
                                     more_pct=round(100 * fmean(x[1] for x in rows), 1), beat_pct=round(100 * fmean(x[2] for x in rows))))
    return out


def _call(r: Reader, i: int, goal: float, score: float, stop: float = STOP) -> list:
    price = r.c[i]
    return ["buy", price, round(price * (1 - stop), 2), None, round(goal, 2), r.days[i], score]


def basket(m: Market, days: list[str], score) -> list[dict]:
    """The stocks with a monthly ranking, the lowest score first. score(symbol, reader, i) None: not in it."""
    signals: dict[str, dict] = {k: {} for k in m.readers}
    rank: dict[str, dict[str, int]] = {k: {} for k in m.readers}
    for d in months(days):
        rows = sorted((x, k) for k, r, i in m.on(d) if (x := score(k, r, i)) is not None)
        place = {k: n for n, (_, k) in enumerate(rows, 1)}
        for k, at in m.at.items():
            if d in at:
                rank[k][d] = place.get(k, 0)
                if 0 < rank[k][d] <= LISTED:
                    r = m.readers[k]
                    signals[k][d] = _call(r, at[d], r.c[at[d]] * 1000, -rank[k][d], NO_STOP)
    return [{**r.s, "signals": signals[k], "rank": rank[k]} for k, r in m.readers.items()]


def bought_low(m: Market, picks: list[tuple[str, int]], way: str, results: bool) -> list[dict]:
    """The stocks with the calls of one of SETUPS. The cheapest for its sector goes first; without results, the one furthest under its high."""
    signals: dict[str, dict] = {k: {} for k in m.readers}
    for k, i in picks:
        r = m.readers[k]
        goal = r.top[i] if way != "dear" else r.bottom[i] + DEAR * (r.top[i] - r.bottom[i])
        if goal > r.c[i]:
            signals[k][r.days[i]] = _call(r, i, goal, -(m.discount(r, i) or 9.0) if results else -r.c[i] / r.top[i])
    sold = lambda r: {d: 0 for d, x in zip(r.days, r.bad) if x} if results else {}
    return [{**r.s, "signals": signals[k], "rank": sold(r)} for k, r in m.readers.items()]


def run(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], live: RuleSet, tries: int = TRIES) -> Value:
    covered = sum(bool((s.get("value") or {}).get("years")) and bool(s["value"].get("shares")) for s in stocks)
    if not covered:
        return Value()
    m, half = Market(stocks), len(days) // 2
    found = events(m, days)
    out = Value(covered=f"{covered}/{len(stocks)}", ahead=_ahead(m, found, days))
    replay = lambda v, exit, money=amount: simulate(v, days, money, p, 0, exit, SLIPPAGE_PCT, SLOTS)
    values = lambda r: [v for _, v in r.curve]
    pct = lambda a, b: round((b / a - 1) * 100, 1)

    def row(key: str, v: list[float], results: list[Result], luck: list[float] | None = None) -> MoneyRow:
        done = [t.gross(0) - t.charges.total > 0 for r in results for t in r.trades if t.closed]
        return MoneyRow(key=key, trades=sum(len(r.trades) for r in results), won_pct=round(100 * fmean(done)) if done else None, return_pct=pct(amount, v[-1]),
                        first_half_pct=pct(amount, v[half - 1]), second_half_pct=pct(v[half - 1], v[-1]), max_drawdown_pct=max_drawdown_pct([amount, *v]),
                        random_pct=pct(amount, median(luck)) if luck else None)

    def scores(key: str):
        return lambda k, r, i: r.pe[i] if key == "cheap" or r.good[i] and (key == "good" or r.up[i]) else None

    ways = {f"{b}.rank": (basket(m, days, scores(b)), "rank") for b in BASKETS}
    ways |= {f"{b}.{w}": (bought_low(m, found[b], w, b.startswith("sale")), "avg50" if w == "avg50" else "goal") for b, w in WAYS}
    for key, (views, exit) in ways.items():
        rnd, luck, r = random.Random(key), [], replay(views, exit)
        for _ in range(tries):
            mixed = [{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in views]
            luck.append(values(replay(mixed, exit))[-1])
        out.money.append(row(key, values(r), [r], luck))
    # what 10 stocks picked at random made, held as long as they stay on their list
    rnd, luck = random.Random(3), []
    for _ in range(max(tries, 1)):
        fixed = {k: rnd.random() for k in m.readers}
        r = replay(basket(m, days, lambda k, r, i: fixed[k] if r.pe[i] else None), "rank")
        luck.append((values(r)[-1], len(luck), r))
    middle = sorted(luck, key=lambda x: x[:2])[len(luck) // 2][2]
    out.money.append(row("random.rank", values(middle), [middle]))

    views = views_of(stocks, live, days[0], market)
    if None not in views:
        lived = lambda money: simulate(views, days, money, p, live.min_rr, live.exit, SLIPPAGE_PCT, live.slots)
        whole, part = lived(amount), lived(amount / 2)
        out.joined.append(row("live", values(whole), [whole]))
        for key, (v, exit) in ways.items():
            r = replay(v, exit, amount / 2)
            out.joined.append(row(f"half live, half {key}", [a + b for a, b in zip(values(part), values(r))], [part, r]))
    out.picks = _picks(m, days[-1])
    return out


def _picks(m: Market, last: str) -> list[Pick]:
    rows = []
    for k, r, i in m.on(last):
        turned = any(r.turned[max(0, i - AGAIN):i + 1])
        if m.sale(r, i) and (r.low[i] or turned):
            rows.append(Pick(symbol=k, pe=round(r.pe[i], 1), sector_pe=round(m.middle_pe(last, r.sector), 1), under_high_pct=round((1 - r.c[i] / r.top[i]) * 100, 1), turned=turned))
    return sorted(rows, key=lambda x: (not x.turned, x.pe / x.sector_pe))
