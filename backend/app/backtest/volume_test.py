"""Does trading from a volume profile work on NSE stocks, alone or added to the live setup? (lab.py, for the job's log)

The rules come from day trading: levels of yesterday's finished session, long and short. A swing trader's version, long only:
- the session is a finished calendar MONTH of Daily candles, used for the month after it, so its levels never move;
- a trend is anchored from its swing low to its swing high.
Daily candles don't show the price of each trade: a day's volume is spread evenly from its low to its high, over ROWS rows.
The value area is the 70% of volume around the busiest price (POC), from VAL up to VAH. A price area is THICK (HVN) or THIN (LVN)
against the average row.

SETUPS, each bought at the open after its evening, stop under the level (at least one average day-range away):
- poc: the month closed above its value area. The first return to the thick area around its POC, then a rising close above it.
- back: the month closed inside its value area. Price falls under VAL and closes back inside. T1 at the POC, the rest at VAH.
- out: a close above VAH on 1.5x volume, a pullback that touches VAH without closing under it, then a close above the high before it.
- anchor: a rising stock comes back, for the first time, to the thick area around the POC of the rise that started the trend.
- ob: the last falling candle before a jump that left a gap, and the first return to it. No profile: what `aplus` is compared with.
- aplus: the same, only where that candle lies on thick volume and the gap in front of it on thin. Target: the next untouched POC.
Other targets are the next thick area above the price, or 3x the risk when there is none.

Three checks against a result that only fits the past: both halves of the period, `other_r` (on the same evenings, other stocks
picked at random with the same plan), and for filters the same number of live calls skipped at random.
"""
from __future__ import annotations

import random
from bisect import bisect_left
from collections.abc import Iterator
from statistics import fmean, median

from pydantic import BaseModel

from app.backtest.charges import buy_charges, sell_charges
from app.backtest.report import SLIPPAGE_PCT, views_of
from app.backtest.rules import RuleSet
from app.backtest.simulate import PARTIAL, Result, RiskParams, simulate
from app.backtest.strong import BIT, KNOWN, average, true_ranges
from app.report.report import max_drawdown_pct

ROWS, VALUE = 100, 0.70
THICK, THIN, CORE = 1.3, 0.7, 0.8  # x the average row; CORE: of the POC's row, the area around it
MIN_MONTH = 10  # sessions a month needs
YEAR, RECENT = 250, 120
CONFIRM, PULLBACK, RETEST = 3, 10, 60  # sessions
LEG_RISE, LEG_DAYS = 1.20, 15
MAX_RISK, UNDER, TARGET_R, MIN_REWARD = 0.12, 0.995, 3, 1.0
POSITION = 10_000  # rupees, for the charges of a call looked at alone
OTHERS, DRAWS, TRIES = 5, 300, 20
MAGNET, MAGNET_DAYS = (1.03, 1.20), 60
SETUPS = {"poc": "First return to the month's busiest price", "back": "Back into the month's value area", "out": "Breakout of the value area, then a pullback",
          "anchor": "Pullback to the busiest price of the trend", "ob": "Order block and gap, without a profile", "aplus": "Order block on thick volume, gap on thin"}
OWN = ("poc", "back", "out", "anchor", "aplus")
FILTERS = {"room": "No thick area within 2x the risk above", "above": "Two closes above last month's value area", "higher": "Last month's value area above the one before",
           "notlower": "Not two lower value areas in a row", "support": "Thick volume between the stop-loss and the price", "shape": "Last month busiest, and closed, in its upper half"}


class Alone(BaseModel):
    """Every call of a setup bought by itself, sold at its own targets or stop. R = profit after costs / money at risk."""
    key: str
    half: int
    calls: int
    won_pct: float | None
    r: float | None
    other_r: float | None  # see above
    luck_pct: float | None  # how often a random choice of other stocks did as well


class MoneyRow(BaseModel):
    key: str
    trades: int
    return_pct: float
    first_half_pct: float
    second_half_pct: float
    max_drawdown_pct: float | None
    random_pct: float | None = None  # the middle of TRIES runs with each evening's calls in a random order
    skipped: int = 0  # filters: live calls left out
    skip_pct: float | None = None  # the middle result of leaving out as many at random
    beats_pct: float | None = None  # how many of those runs the filter beat


class Magnet(BaseModel):
    """Is an untouched POC above the price reached more often than a level as far away in other stocks?"""
    half: int
    cases: int
    reached_pct: float | None
    other_pct: float | None


class Value(BaseModel):
    alone: list[Alone] = []
    money: list[MoneyRow] = []  # the setups as the whole account: setup.way to sell.market
    joined: list[MoneyRow] = []  # the live setup, with their calls added
    filters: list[MoneyRow] = []  # the live setup, with calls left out
    magnets: list[Magnet] = []


class Profile:
    def __init__(self, h: list[float], lo: list[float], v: list[float], a: int, b: int) -> None:
        """Of the sessions a to b, both included."""
        self.low, self.high = min(lo[a:b + 1]), max(h[a:b + 1])
        self.step = (self.high - self.low) / ROWS or 1e-9
        edge = [0.0] * (ROWS + 1)
        for i in range(a, b + 1):
            x, y = self.row(lo[i]), self.row(h[i])
            edge[x] += v[i] / (y - x + 1)
            edge[y + 1] -= v[i] / (y - x + 1)
        self.at, run = [], 0.0
        for x in edge[:-1]:
            run += x
            self.at.append(max(0.0, run))
        total = sum(self.at)
        self.mean = total / ROWS
        top = max(self.at)
        p = x = y = self.at.index(top)
        inside = top
        while inside < VALUE * total and (x > 0 or y < ROWS - 1):
            up, down = self.at[y + 1] if y < ROWS - 1 else -1.0, self.at[x - 1] if x > 0 else -1.0
            if up >= down:
                y, inside = y + 1, inside + up
            else:
                x, inside = x - 1, inside + down
        self.poc, self.val, self.vah = self.price(p + 0.5), self.price(x), self.price(y + 1)
        x = y = p
        while x > 0 and self.at[x - 1] >= CORE * top:
            x -= 1
        while y < ROWS - 1 and self.at[y + 1] >= CORE * top:
            y += 1
        self.core = self.price(x), self.price(y + 1)

    def row(self, price: float) -> int:
        return min(ROWS - 1, max(0, int((price - self.low) / self.step)))

    def price(self, row: float) -> float:
        return self.low + row * self.step

    def share(self, a: float, b: float) -> float:
        """Volume between two prices, 1 = the average row. Nothing was traded outside the profile."""
        if not self.mean or b <= self.low or a >= self.high:
            return 0.0
        rows = self.at[self.row(a):self.row(b) + 1]
        return sum(rows) / len(rows) / self.mean

    def next_thick(self, price: float) -> float | None:
        """The lower edge of the first thick area that starts above the price."""
        if price >= self.high:
            return None
        for i in range(self.row(price) + 1 if price >= self.low else 0, ROWS):
            if self.at[i] >= THICK * self.mean and (i == 0 or self.at[i - 1] < THICK * self.mean):
                return self.price(i)
        return None


class Reader:
    """One stock, read evening by evening. What it says about evening i uses the candles up to i only."""

    def __init__(self, s: dict) -> None:
        self.days, self.o, self.h, self.lo, self.c, self.v = (s[k] for k in ("days", *"ohlcv"))
        self.signs = s["signs"]
        self.atr, self.a50, self.v20 = average(true_ranges(self.h, self.lo, self.c), 14), average(self.c, 50), average(self.v, 20)
        starts = [i for i, d in enumerate(self.days) if not i or d[:7] != self.days[i - 1][:7]]
        # finished months only: (first session, last session, profile)
        self.months = [(a, b - 1, Profile(self.h, self.lo, self.v, a, b - 1)) for a, b in zip(starts, starts[1:]) if b - a >= MIN_MONTH]
        self.ends = [b for _, b, _ in self.months]
        self.touched = [next((j for j in range(b + 1, len(self.c)) if self.h[j] >= p.poc >= self.lo[j] or (self.c[j] - p.poc) * (self.c[b] - p.poc) < 0), None) for _, b, p in self.months]

    def finished(self, i: int) -> int:
        """How many months were over before the evening i."""
        return bisect_left(self.ends, i)

    def profile(self, i: int, n: int) -> Profile:
        return Profile(self.h, self.lo, self.v, max(0, i - n + 1), i)

    def naked(self, i: int, price: float) -> float | None:
        """The nearest POC of a finished month above the price that no later candle has reached."""
        above = [p.poc for (_, _, p), t in zip(self.months[:self.finished(i)], self.touched) if p.poc > price and (t is None or t > i)]
        return min(above, default=None)

    def buy(self, i: int, under: float, t1: float | None = None, final: float | None = None, naked: bool = False) -> list | None:
        """[action, price, stop, T1, final, day], or None when the stop is too far or the target too close."""
        price, atr = self.c[i], self.atr[i]
        if atr is None or not self.signs[i] & KNOWN:
            return None
        stop = min(under * UNDER, price - atr)
        risk = price - stop
        if risk > MAX_RISK * price:
            return None
        if final is None:
            final = (self.naked(i, price) if naked else None) or self.profile(i, YEAR).next_thick(price) or price + TARGET_R * risk
        if final - price < MIN_REWARD * risk:
            return None
        return ["buy", price, round(stop, 2), round(t1, 2) if t1 and price < t1 < final else None, round(final, 2), self.days[i]]

    def bounce(self, t: int, bottom: float, top: float) -> int | None:
        """The evening that confirms a touch of an area in session t: a rising candle that closes above it. A close under it ends the wait."""
        for i in range(t, min(t + CONFIRM + 1, len(self.c))):
            if self.c[i] < bottom:
                return None
            if self.c[i] > max(top, self.o[i], self.c[i - 1]):
                return i
        return None

    def monthly(self) -> Iterator[tuple[str, int, list | None]]:
        n = len(self.c)
        for k, (_, end, p) in enumerate(self.months):
            until = next((b for b in range(end + 1, n) if self.days[b][:7] != self.days[end + 1][:7]), n)  # the month after it
            after = range(end + 1, until)
            if self.c[end] > p.vah:
                t = next((j for j in after if self.lo[j] <= p.core[1]), None)
                i = self.bounce(t, *p.core) if t else None
                if i:
                    yield "poc", i, self.buy(i, min(p.core[0], *self.lo[t:i + 1]))
            elif self.c[end] >= p.val:
                t = next((j for j in after if self.lo[j] < p.val), None)
                i = next((j for j in range(t, until) if self.c[j] > max(p.val, self.o[j])), None) if t else None
                if i and self.c[i] < p.vah:
                    yield "back", i, self.buy(i, min(self.lo[t:i + 1]), p.poc, p.vah)
            b = next((j for j in after if self.c[j] > p.vah >= self.c[j - 1]), None)
            if b and self.v20[b - 1] and self.v[b] >= 1.5 * self.v20[b - 1]:
                touched = False
                for i in range(b + 1, min(b + 1 + PULLBACK, n)):
                    if self.c[i] < p.vah:
                        break
                    if touched and self.c[i] > max(self.h[b:i]):
                        yield "out", i, self.buy(i, min(self.lo[b + 1:i + 1]))
                        break
                    touched = touched or self.lo[i] <= p.vah + 0.5 * self.atr[b]

    def anchored(self) -> Iterator[tuple[str, int, list | None]]:
        seen = None
        for i in range(RECENT, len(self.c)):
            if self.c[i] <= self.a50[i] or self.a50[i] <= self.a50[i - 10]:
                continue
            a = i - RECENT + 1
            low = min(range(a, i + 1), key=self.lo.__getitem__)
            top = max(range(low, i + 1), key=self.h.__getitem__)
            if top == i or top - low < LEG_DAYS or self.h[top] < LEG_RISE * self.lo[low] or (low, top) == seen:
                continue
            core = Profile(self.h, self.lo, self.v, low, top).core
            t = next((j for j in range(top + 1, i + 1) if self.lo[j] <= core[1]), None)
            if t is None:
                continue
            seen = low, top  # the first return only
            if t == i and (e := self.bounce(t, *core)) and self.c[e] > self.a50[e]:
                yield "anchor", e, self.buy(e, min(core[0], *self.lo[t:e + 1]))

    def blocks(self) -> Iterator[tuple[str, int, list | None]]:
        used = set()
        for j in range(20, len(self.c) - 2):
            if self.lo[j + 1] - self.h[j - 1] < 0.5 * self.atr[j]:
                continue
            k = next((k for k in range(j - 1, j - 6, -1) if self.c[k] < self.o[k]), None)
            if k is None or k in used:
                continue
            used.add(k)
            bottom, top = self.lo[k], self.h[k]
            t = next((t for t in range(j + 2, min(j + 2 + RETEST, len(self.c))) if self.lo[t] <= top), None)
            i = self.bounce(t, bottom, top) if t else None
            if not i:
                continue
            low = min(bottom, *self.lo[t:i + 1])
            yield "ob", i, self.buy(i, low, naked=True)
            p = self.profile(t - 1, RECENT)
            if p.share(bottom, top) >= THICK and p.share(self.h[j - 1], self.lo[j + 1]) <= THIN:
                yield "aplus", i, self.buy(i, low, naked=True)

    def signals(self) -> dict[str, dict[str, list]]:
        out: dict[str, dict[str, list]] = {k: {} for k in SETUPS}
        for source in (self.monthly(), self.anchored(), self.blocks()):
            for key, i, sig in source:
                if sig:
                    out[key][self.days[i]] = sig
        return out

    def passes(self, i: int, sig: list) -> dict[str, bool]:
        """FILTERS for a live call of evening i. What can't be read yet passes."""
        price, risk, recent, n = sig[1], sig[1] - sig[2], self.profile(i, RECENT), self.finished(i)
        wall, last = recent.next_thick(price), self.months[max(0, n - 3):n]
        out = {"room": wall is None or wall >= price + 2 * risk, "support": recent.share(sig[2], price) >= THICK, "above": True, "higher": True, "notlower": True, "shape": True}
        if last:
            _, end, p = last[-1]
            half = (p.low + p.high) / 2
            out |= {"above": min(self.c[i - 1:i + 1]) > p.vah, "shape": p.poc > half and self.c[end] > half}
        moves = [(b[2].val > a[2].val and b[2].vah > a[2].vah, b[2].val < a[2].val and b[2].vah < a[2].vah) for a, b in zip(last, last[1:])]
        if moves:
            out["higher"] = moves[-1][0]
        if len(moves) == 2:
            out["notlower"] = not (moves[0][1] and moves[1][1])
        return out


COST = (buy_charges(POSITION).total + sell_charges(POSITION).total) / POSITION


def outcome(s: dict, i: int, sig: list) -> float | None:
    """R of a call of evening i bought by itself at the next open, as in simulate.py: stop first, half at T1 and the stop then at
    the buy price. A call still open counts at the last close. None when it isn't bought."""
    o, h, lo, c = s["o"], s["h"], s["l"], s["c"]
    if i + 1 >= len(c):
        return None
    _, _, stop, t1, final, *_ = sig
    price, worse = o[i + 1] * (1 + SLIPPAGE_PCT / 100), 1 - SLIPPAGE_PCT / 100
    if o[i + 1] <= stop or final - price < MIN_REWARD * (price - stop):
        return None
    risk, left, got, at = price - stop, 1.0, 0.0, stop
    t1 = t1 if t1 and t1 > price else None
    for j in range(i + 1, len(c)):
        if lo[j] <= at:
            got, left = got + left * min(at, o[j]) * worse, 0.0
            break
        if t1 and h[j] >= t1:
            got, left, at, t1 = got + PARTIAL * max(t1, o[j]), left - PARTIAL, price, None
        if h[j] >= final:
            got, left = got + left * max(final, o[j]), 0.0
            break
    return (got + left * c[-1] - price - COST * price) / risk


def _moved(sig: list, reader: Reader, i: int, other: Reader, k: int) -> list | None:
    """The same plan for another stock: every distance from the price is as many average day-ranges."""
    if not other.signs[k] & KNOWN or not other.atr[k] or not reader.atr[i]:
        return None
    x = other.atr[k] / reader.atr[i]
    put = lambda level: None if level is None else other.c[k] + (level - sig[1]) * x
    return ["buy", other.c[k], put(sig[2]), put(sig[3]), put(sig[4]), sig[5]]


def _alone(found: dict[str, dict[str, list[list]]], readers: dict[str, Reader], by: dict[str, dict], days: list[str]) -> list[Alone]:
    """found: setup -> symbol -> evening -> call."""
    mid, names, rnd, out = days[len(days) // 2], sorted(readers), random.Random(5), []
    place = {k: {d: i for i, d in enumerate(r.days)} for k, r in readers.items()}
    mean = lambda xs: round(fmean(xs), 2) if xs else None
    for key in SETUPS:
        halves: tuple[list, list] = ([], [])
        for sym, calls in found[key].items():
            for d, sig in calls.items():
                i = place[sym][d]
                if not days[0] <= d <= days[-1] or (r := outcome(by[sym], i, sig)) is None:
                    continue
                others = []
                for name in rnd.sample(names, min(len(names), 4 * OTHERS)):
                    k = place[name].get(d)
                    plan = _moved(sig, readers[sym], i, readers[name], k) if k is not None and name != sym else None
                    if plan and (x := outcome(by[name], k, plan)) is not None:
                        others.append(x)
                    if len(others) == OTHERS:
                        break
                halves[d >= mid].append((r, others))
        for half, rows in enumerate(halves):
            both = [(r, xs) for r, xs in rows if xs]
            real = fmean(r for r, _ in both) if both else 0.0
            as_good = sum(fmean(rnd.choice(xs) for _, xs in both) >= real for _ in range(DRAWS)) if both else 0
            out.append(Alone(key=key, half=half + 1, calls=len(rows), won_pct=round(100 * sum(r > 0 for r, _ in rows) / len(rows), 1) if rows else None, r=mean([r for r, _ in rows]),
                             other_r=mean([fmean(xs) for _, xs in both]), luck_pct=round(100 * as_good / DRAWS, 1) if both else None))
    return out


def _magnets(readers: dict[str, Reader], days: list[str]) -> list[Magnet]:
    mid, names, rnd = days[len(days) // 2], sorted(readers), random.Random(6)
    place = {k: {d: i for i, d in enumerate(r.days)} for k, r in readers.items()}
    rows: tuple[list, list] = ([], [])
    reached = lambda r, i, level: max(r.h[i + 1:i + 1 + MAGNET_DAYS]) >= level
    for r in readers.values():
        for end in r.ends:
            if not days[0] <= r.days[end] <= days[-1] or end + MAGNET_DAYS >= len(r.c) or not r.signs[end] & KNOWN or not r.atr[end]:
                continue
            level = r.naked(end, r.c[end] * MAGNET[0])  # not the month that ends that evening: it was traded there
            if level is None or level > r.c[end] * MAGNET[1]:
                continue
            others = []
            for name in rnd.sample(names, min(len(names), 2 * OTHERS)):
                x, k = readers[name], place[name].get(r.days[end])
                if x is not r and k is not None and k + MAGNET_DAYS < len(x.c) and x.signs[k] & KNOWN and x.atr[k]:
                    others.append(reached(x, k, x.c[k] + (level - r.c[end]) * x.atr[k] / r.atr[end]))
            if others:
                rows[r.days[end] >= mid].append((reached(r, end, level), fmean(others)))
    share = lambda xs: round(100 * fmean(xs), 1) if xs else None
    return [Magnet(half=n + 1, cases=len(x), reached_pct=share([a for a, _ in x]), other_pct=share([b for _, b in x])) for n, x in enumerate(rows)]


def run(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], live: RuleSet, tries: int = TRIES) -> Value:
    stocks = [s for s in stocks if len(s["c"]) > RECENT]
    views = views_of(stocks, live, days[0], market) if stocks else [None]
    if None in views:
        return Value()
    by, readers = {s["symbol"]: s for s in stocks}, {s["symbol"]: Reader(s) for s in stocks}
    found: dict[str, dict[str, dict[str, list]]] = {k: {} for k in SETUPS}
    for sym, r in readers.items():
        for key, calls in r.signals().items():
            found[key][sym] = calls
    # the day's buys are ranked as in the live setup: the strongest stock over 3 months first
    rise: dict[str, dict[str, float]] = {}
    for s in stocks:
        for i in range(63, len(s["c"])):
            rise.setdefault(s["days"][i], {})[s["symbol"]] = s["c"][i] / s["c"][i - 63]
    order = {d: sorted(row.values()) for d, row in rise.items()}
    rank = lambda sym, d: round(bisect_left(order[d], rise[d][sym]) / max(1, len(order[d]) - 1), 3) if sym in rise.get(d, {}) else 0.0
    allowed = lambda d, check: check == "all" or bool(market.get(d, 0) & BIT[check])
    calls_of = lambda key, sym, check: {d: [*x, rank(sym, d)] for d, x in found[key][sym].items() if d >= days[0] and allowed(d, check)}
    mid, middle = len(days) // 2, lambda xs: round((median(xs) / amount - 1) * 100, 1) if xs else None
    end = lambda r: r.curve[-1][1]

    def row(key: str, views: list[dict], exit: str, min_rr: float, tries: int = tries) -> MoneyRow:
        replay = lambda v: simulate(v, days, amount, p, min_rr, exit, SLIPPAGE_PCT)
        r: Result = replay(views)
        values, rnd = [v for _, v in r.curve], random.Random(key)
        luck = [end(replay([{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in views])) for _ in range(tries)]
        return MoneyRow(key=key, trades=len(r.trades), return_pct=round((values[-1] / amount - 1) * 100, 1), first_half_pct=round((values[mid - 1] / amount - 1) * 100, 1),
                        second_half_pct=round((values[-1] / values[mid - 1] - 1) * 100, 1), max_drawdown_pct=max_drawdown_pct([amount, *values]), random_pct=middle(luck))

    out = Value(alone=_alone(found, readers, by, days), magnets=_magnets(readers, days))
    for key in SETUPS:
        for check in ("all", "nifty50"):
            for name, exit, min_rr in (("own", "today", MIN_REWARD), (live.exit, live.exit, live.min_rr)):
                # without `events`, "today" is the plan alone: half at T1, the rest at the target or the stop
                mine = [{**s, "events": {}, "signals": calls_of(key, s["symbol"], check)} for s in stocks]
                out.money.append(row(f"{key}.{name}.{check}", mine, exit, min_rr))
    out.joined.append(row("live", views, live.exit, live.min_rr))
    for name, keys in (*((k, (k,)) for k in OWN), ("all five", OWN)):
        added = [{**v, "signals": {**{d: x for k in keys for d, x in calls_of(k, v["symbol"], live.market).items()}, **v["signals"]}} for v in views]
        out.joined.append(row(f"live + {name}", added, live.exit, live.min_rr))

    calls = [(v["symbol"], d) for v in views for d in v["signals"]]
    passed = {(v["symbol"], d): readers[v["symbol"]].passes(bisect_left(v["days"], d), x) for v in views for d, x in v["signals"].items()}
    keep = lambda left: [{**v, "signals": {d: x for d, x in v["signals"].items() if (v["symbol"], d) in left}} for v in views]
    for f in FILTERS:
        left = {k for k in calls if passed[k][f]}
        x, rnd = row(f, keep(left), live.exit, live.min_rr), random.Random(f)
        x.skipped = len(calls) - len(left)
        if x.skipped and left and tries:
            others = [end(simulate(keep(set(rnd.sample(calls, len(left)))), days, amount, p, live.min_rr, live.exit, SLIPPAGE_PCT)) for _ in range(tries)]
            x.skip_pct, x.beats_pct = middle(others), round(100 * sum((1 + x.return_pct / 100) * amount > y for y in others) / tries)
        out.filters.append(x)
    return out
