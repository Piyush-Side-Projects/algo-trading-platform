"""When to be in the market, and with how much: the live setup with one lever at a time, then together (lab.py, Nifty 500 list
and each narrower one).

Every evening is one of three kinds, read from that evening's closes only:
- strong: the Nifty 50 is above its 50-day average and at least half of the Nifty 500 stocks are above their 200-day (about
  40-week) average;
- weak: neither is true;
- choppy: one of the two.
Both limits are the plain middle, not values picked because they fitted the past. The live setup never buys while the Nifty 50 is
under its 50-day average, so weak evenings are already cash for new buys.

`LEVERS` stay few on purpose: each is one idea with one setting.

`GAUGES` are two other ways to tell a good evening from a bad one, each tried with the same four `PLANS`:
- working: the middle breakout of the last 20 sessions is above its buy price, so breakouts pay at the moment;
- quiet: the Nifty 50 moved less a day over 20 sessions than it usually did in the year before.
"""
from __future__ import annotations

import math
import random
from bisect import bisect_left, bisect_right
from datetime import date, timedelta
from statistics import fmean, median, pstdev

from pydantic import BaseModel

from app.backtest.rules import BY_KEY, RuleSet
from app.backtest.simulate import RiskParams, Result, simulate
from app.backtest.strong import BIT, KNOWN, MOST200
from app.backtest.report import SLIPPAGE_PCT, views_of
from app.report.report import max_drawdown_pct

KINDS = ("strong", "choppy", "weak")
WIDER = 1.5  # x the usual distance of the stop-loss
BEST_OF_SECTOR = 3
GAUGE_DAYS = 20
GAUGES = {"working": "Recent breakouts are above their buy price", "quiet": "The Nifty 50 is calmer than usual"}
PLANS = {  # (share of the usual risk on a good evening, on a bad one); 0 = no buys
    "cash": (1.0, 0.0),
    "half": (1.0, 0.5),
    "double": (2.0, 1.0),
    "both": (2.0, 0.5),
}
GAUGED = ("lead.weak50.nifty50", "lead.week40.nifty50")  # the live setup, and the same buys held longer
YEAR = 250
START_EVERY = 21  # sessions
ORDERS = 5
# way -> (sessions a breakout counts as recent, share of the usual risk on a good evening, on a bad one). The first ones have no gauge or a wrong one:
# if they do as well as the rule, its gain comes from the size of the buys and not from the timing.
WAYS = {
    "live": (0, 1.0, 1.0), "always 1.25x": (0, 1.25, 1.25), "always 2x": (0, 2.0, 2.0), "the wrong way round": (20, 0.5, 2.0),
    "rule 2x / half": (20, 2.0, 0.5), "rule 1.5x / half": (20, 1.5, 0.5), "rule, last 10 days": (10, 2.0, 0.5), "rule, last 40 days": (40, 2.0, 0.5),
}
FOLLOW = 60  # sessions a breakout is followed
TRIES = 30
LEVERS = {
    "live": "The live setup",
    "cash": "Buy only in a strong market",
    "out": "Buy only in a strong market, sell everything in a weak one",
    "less": "Half the risk and half the money per stock in a choppy market",
    "wide": "Stop-loss 1.5x as far in a choppy market, fewer shares for the same risk",
    "sector": "In a choppy market only stocks of leading sectors",
    "best": "Only the 3 strongest stocks of each sector",
    "more": "Double risk in a strong market",
    "careful": "Together: choppy = half, wider stop, leading sectors and their 3 strongest; weak = cash",
    "full": "The same, with double risk in a strong market",
}


class LeverRow(BaseModel):
    key: str
    label: str
    trades: int
    return_pct: float
    first_half_pct: float
    second_half_pct: float
    max_drawdown_pct: float | None
    random_pct: float | None = None  # the middle of TRIES runs with each evening's calls in a random order


class GaugeRow(BaseModel):
    """What the breakouts did that came on good or bad evenings of a gauge, or in calm or jumpy stocks, in one half."""
    gauge: str
    group: str
    half: int
    evenings: int | None
    calls: int
    up_pct: float | None  # as in KindRow
    stopped_pct: float | None
    wide_stopped_pct: float | None


class ProofRow(BaseModel):
    """One way to size the live setup's buys, over a year from each of many start dates, each with the calls in several orders."""
    way: str
    runs: int
    middle_pct: float
    worst_pct: float  # the lowest tenth of the runs
    fall_pct: float  # the middle of the largest falls
    better_pct: float  # how often it beat the live setup from the same date with the same order
    gain_pct: float  # the middle of the differences
    by_start: list[float]  # the middle difference for each start date, oldest first


class KindRow(BaseModel):
    """What followed on the evenings of one kind, in one half of the period."""
    kind: str
    half: int
    evenings: int
    nifty_pct: float  # what the Nifty 50 made on the sessions after them, added up
    stock_pct: float  # the average stock, the same way
    calls: int
    up_pct: float | None  # of the breakouts: rose 20% before falling 10% within FOLLOW sessions
    stopped_pct: float | None  # fell to the usual stop-loss first, before gaining as much as was risked
    wide_stopped_pct: float | None  # the same with the wider stop-loss
    leading_up_pct: float | None  # up_pct in leading sectors
    other_up_pct: float | None
    best_up_pct: float | None  # up_pct of the 3 strongest of a sector
    sectors: list[str] = []  # the sectors that made most on those sessions


def kinds(market: dict[str, int]) -> dict[str, str]:
    return {d: KINDS[2 - bool(m & BIT["nifty50"]) - bool(m & MOST200)] for d, m in market.items()}


def best_of_sector(stocks: list[dict]) -> dict[str, set[str]]:
    """day -> symbols of the strongest BEST_OF_SECTOR stocks of every sector over 3 months. A stock without a sector counts as one of its own."""
    rows: dict[str, dict[str, list]] = {}
    for s in stocks:
        for i in range(63, len(s["c"])):
            rows.setdefault(s["days"][i], {}).setdefault(s.get("sector") or s["symbol"], []).append((s["c"][i] / s["c"][i - 63], s["symbol"]))
    return {d: {sym for group in by.values() for _, sym in sorted(group, reverse=True)[:BEST_OF_SECTOR]} for d, by in rows.items()}


def _wider(sig: list) -> list:
    return [*sig[:2], round(sig[1] - WIDER * (sig[1] - sig[2]), 2), *sig[3:]]


def lever(key: str, views: list[dict], kind: dict[str, str], top: dict[str, set[str]]) -> tuple[list[dict], dict[str, float], dict[str, float], set[str]]:
    """(the calls left, share of the usual risk per evening, share of the usual largest position, evenings on which everything is sold)."""
    choppy = lambda d: kind.get(d, "weak") != "strong"
    both = key in ("careful", "full")
    out = []
    for v in views:
        signals = {}
        for d, x in v["signals"].items():
            if key in ("cash", "out") and choppy(d) or both and kind.get(d) == "weak":
                continue
            if (key == "sector" or both) and choppy(d) and not v["signs"][bisect_left(v["days"], d)] & BIT["sector"]:
                continue
            if (key == "best" or both and choppy(d)) and v["symbol"] not in top.get(d, ()):
                continue
            signals[d] = _wider(x) if (key == "wide" or both) and choppy(d) else x
        out.append({**v, "signals": signals})
    risk = {d: 0.5 if (key == "less" or both) and choppy(d) else 2.0 if key in ("more", "full") and not choppy(d) else 1.0 for d in kind}
    size = {d: min(1.0, x) for d, x in risk.items()}
    return out, risk, size, {d for d, k in kind.items() if k == "weak"} if key == "out" or both else set()


def levers(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], rule: RuleSet, tries: int = TRIES) -> list[LeverRow]:
    views = views_of(stocks, rule, days[0], market)
    if None in views:
        return []
    kind, top = kinds(market), best_of_sector(stocks)
    return [_lever_row(key, label, left, days, amount, p, rule, scale, tries) for key, label in LEVERS.items() for left, *scale in [lever(key, views, kind, top)]]


def _lever_row(key: str, label: str, views: list[dict], days: list[str], amount: float, p: RiskParams, rule: RuleSet, scale: tuple | None, tries: int) -> LeverRow:
    run = lambda v: simulate(v, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots, scale=scale)
    r: Result = run(views)
    values, mid = [v for _, v in r.curve], len(days) // 2
    rnd = random.Random(key)
    luck = [run([{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in views]).curve[-1][1] for _ in range(tries)]
    return LeverRow(key=key, label=label, trades=len(r.trades), return_pct=round((values[-1] / amount - 1) * 100, 1), first_half_pct=round((values[mid - 1] / amount - 1) * 100, 1),
                    second_half_pct=round((values[-1] / values[mid - 1] - 1) * 100, 1), max_drawdown_pct=max_drawdown_pct([amount, *values]),
                    random_pct=round((median(luck) / amount - 1) * 100, 1) if luck else None)


def _follow(s: dict, i: int, up: float, stop: float) -> bool | None:
    """From the open of session i: did it reach `up` before `stop` within FOLLOW sessions? None when neither has happened."""
    for j in range(i, min(i + FOLLOW, len(s["c"]))):
        if s["l"][j] <= stop:
            return False
        if s["h"][j] >= up:
            return True
    return None


def followed(stocks: list[dict], days: list[str], market: dict[str, int], nifty: dict[str, float]) -> list[KindRow]:
    """Every breakout the live setup looks for, also those it may not buy because the Nifty 50 is weak."""
    views = views_of(stocks, BY_KEY["lead.weak50.all"], days[0], market)
    if None in views or not nifty:
        return []
    kind, top, known = kinds(market), best_of_sector(stocks), sorted(nifty)
    place = {d: i for i, d in enumerate(days)}
    mid = len(days) // 2
    moves: dict[tuple[str, int], dict[str, list[float]]] = {}
    for s in stocks:
        a = max(1, bisect_left(s["days"], days[0]))
        for i in range(a, len(s["days"])):
            before = s["days"][i - 1]
            if before in kind and s["days"][i] in place:
                moves.setdefault((kind[before], int(place[s["days"][i]] >= mid)), {}).setdefault(s.get("sector") or "", []).append(s["c"][i] / s["c"][i - 1] - 1)
    calls: dict[tuple[str, int], list[tuple]] = {}
    for v in views:
        for d, x in v["signals"].items():
            i = bisect_right(v["days"], d)
            if d not in place or i >= len(v["days"]):
                continue
            o, risk = v["o"][i], x[1] - x[2]
            calls.setdefault((kind.get(d, "weak"), int(place[d] >= mid)), []).append((
                _follow(v, i, o * 1.2, o * 0.9), _follow(v, i, o + risk, o - risk), _follow(v, i, o + risk, o - WIDER * risk),
                bool(v["signs"][i - 1] & BIT["sector"]), v["symbol"] in top.get(d, ())))
    out = []
    share = lambda xs, want: round(100 * sum(x is want for x in xs) / len(xs), 1) if xs else None
    for half in (0, 1):
        for k in KINDS:
            evenings = [d for d in (days[:mid], days[mid:])[half] if kind.get(d) == k]
            got, by = calls.get((k, half), []), moves.get((k, half), {})
            index = [nifty[known[j]] / nifty[known[j - 1]] - 1 for d in evenings if 0 < (j := bisect_right(known, d)) < len(known)]
            every = [x for xs in by.values() for x in xs]
            count = len(every) / max(1, len(stocks))  # sessions the average stock was in
            ranked = sorted(((fmean(xs), name) for name, xs in by.items() if name), reverse=True)
            out.append(KindRow(kind=k, half=half + 1, evenings=len(evenings), nifty_pct=round(sum(index) * 100, 1), stock_pct=round(fmean(every) * count * 100, 1) if every else 0.0,
                               calls=len(got), up_pct=share([g[0] for g in got], True), stopped_pct=share([g[1] for g in got], False), wide_stopped_pct=share([g[2] for g in got], False),
                               leading_up_pct=share([g[0] for g in got if g[3]], True), other_up_pct=share([g[0] for g in got if not g[3]], True), best_up_pct=share([g[0] for g in got if g[4]], True),
                               sectors=[f"{name} {x * count * 100:+.0f}%" for x, name in ranked[:4]]))
    return out


def gauges(stocks: list[dict], days: list[str], market: dict[str, int], nifty: dict[str, float], recent: int = GAUGE_DAYS) -> dict[str, dict[str, bool]]:
    """gauge -> evening -> good. Read from closes up to that evening. An evening it can't be read on is left out, and counts as good.
    recent: how many sessions back a breakout still counts for `working`."""
    known = sorted(nifty)
    moves = [nifty[b] / nifty[a] - 1 for a, b in zip(known, known[1:])]
    size = [pstdev(moves[max(0, i - GAUGE_DAYS + 1):i + 1]) if i >= GAUGE_DAYS - 1 else None for i in range(len(moves))]
    quiet = {}
    for i, x in enumerate(size):
        year = [y for y in size[max(0, i - 250):i] if y is not None]
        if x is not None and len(year) >= 60:
            quiet[known[i + 1]] = x < median(year)
    since = (date.fromisoformat(days[0]) - timedelta(days=20 + 2 * recent)).isoformat()
    views = views_of(stocks, BY_KEY["lead.weak50.all"], since, market)
    place = {d: i for i, d in enumerate(d for d in known if d >= since)}
    sums: dict[str, list[float]] = {}
    for v in views if None not in views else ():
        for d in v["signals"]:
            i = bisect_right(v["days"], d)
            for j in range(i, len(v["days"])):  # from the day of the buy, for as long as the call is one of the recent ones
                day = v["days"][j]
                if d not in place or place.get(day, math.inf) - place[d] > recent:
                    break
                sums.setdefault(day, []).append(v["c"][j] / v["o"][i] - 1)
    return {"working": {d: median(x) > 0 for d, x in sums.items()}, "quiet": quiet}


def gauged(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], nifty: dict[str, float], tries: int = TRIES) -> list[LeverRow]:
    good, rows = gauges(stocks, days, market, nifty), []
    for name in GAUGED:
        rule = BY_KEY[name]
        views = views_of(stocks, rule, days[0], market)
        if None in views:
            continue
        rows.append(_lever_row(name, rule.label, views, days, amount, p, rule, None, tries))
        for g, label in GAUGES.items():
            for plan, (up, down) in PLANS.items():
                risk = {d: up if ok else down for d, ok in good[g].items()}
                left = [{**v, "signals": {d: x for d, x in v["signals"].items() if risk.get(d, 1.0)}} for v in views]
                rows.append(_lever_row(f"{name} {g} {plan}", f"{label}: {plan}", left, days, amount, p, rule, (risk, {d: min(1.0, x) for d, x in risk.items()}, set()), tries))
    return rows


def _range_pct(s: dict, i: int) -> float:
    """The average day's high to low over the last GAUGE_DAYS sessions up to i, in % of the close."""
    a = max(0, i - GAUGE_DAYS + 1)
    return fmean(s["h"][j] - s["l"][j] for j in range(a, i + 1)) / s["c"][i] * 100


def gauge_rows(stocks: list[dict], days: list[str], market: dict[str, int], nifty: dict[str, float]) -> list[GaugeRow]:
    """Every breakout, also those bought by nobody because the Nifty 50 is weak."""
    views = views_of(stocks, BY_KEY["lead.weak50.all"], days[0], market)
    if None in views or not nifty:
        return []
    good, mid = gauges(stocks, days, market, nifty), len(days) // 2
    place = {d: i for i, d in enumerate(days)}
    calls = []
    for v in views:
        for d, x in v["signals"].items():
            i = bisect_right(v["days"], d)
            if d in place and i < len(v["days"]):
                o, risk = v["o"][i], x[1] - x[2]
                calls.append((d, int(place[d] >= mid), _range_pct(v, i - 1), _follow(v, i, o * 1.2, o * 0.9), _follow(v, i, o + risk, o - risk), _follow(v, i, o + risk, o - WIDER * risk)))
    share = lambda xs, want: round(100 * sum(x is want for x in xs) / len(xs), 1) if xs else None
    row = lambda gauge, group, half, evenings, got: GaugeRow(gauge=gauge, group=group, half=half + 1, evenings=evenings, calls=len(got), up_pct=share([c[3] for c in got], True),
                                                             stopped_pct=share([c[4] for c in got], False), wide_stopped_pct=share([c[5] for c in got], False))
    ranges = sorted(c[2] for c in calls)
    cut = [ranges[len(ranges) * k // 3] for k in (1, 2)] if ranges else [0.0, 0.0]
    out = []
    for half, span in enumerate((days[:mid], days[mid:])):
        for g in GAUGES:
            for ok in (True, False):
                evenings = {d for d in span if good[g].get(d) is ok}
                out.append(row(g, "good" if ok else "bad", half, len(evenings), [c for c in calls if c[0] in evenings]))
        for k, name in enumerate(("calm", "middle", "jumpy")):
            out.append(row("stock", name, half, None, [c for c in calls if c[1] == half and (c[2] >= cut[0]) + (c[2] >= cut[1]) == k]))
    return out


def proof(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], nifty: dict[str, float], rule: RuleSet, orders: int = ORDERS) -> list[ProofRow]:
    """WAYS on the live buys, from a new start date every START_EVERY sessions. The years overlap, so the runs are not independent."""
    views = views_of(stocks, rule, days[0], market)
    starts = range(0, len(days) - YEAR + 1, START_EVERY)
    if None in views or not starts:
        return []
    read = {n: gauges(stocks, days, market, nifty, n)["working"] for n in {n for n, *_ in WAYS.values()} if n}
    rnd = random.Random(5)
    shuffled = [views, *([{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in views] for _ in range(orders))]
    made: dict[str, list[list[tuple[float, float]]]] = {}
    for way, (n, up, down) in WAYS.items():
        risk = {d: (up if read[n].get(d, True) else down) if n else up for d in days}
        scale = (risk, {d: min(1.0, x) for d, x in risk.items()}, set())
        made[way] = [[_year(vs, days[a:a + YEAR], amount, p, rule, scale) for vs in shuffled] for a in starts]
    out = []
    for way, rows in made.items():
        results = sorted(x for row in rows for x, _ in row)
        apart = [[x - base for (x, _), (base, _) in zip(row, live)] for row, live in zip(rows, made["live"])]
        every = [x for row in apart for x in row]
        out.append(ProofRow(way=way, runs=len(results), middle_pct=round(median(results), 1), worst_pct=round(results[len(results) // 10], 1), fall_pct=round(median(f for row in rows for _, f in row), 1),
                            better_pct=round(100 * sum(x > 0 for x in every) / len(every)), gain_pct=round(median(every), 1), by_start=[round(median(row), 1) for row in apart]))
    return out


def _year(views: list[dict], days: list[str], amount: float, p: RiskParams, rule: RuleSet, scale: tuple) -> tuple[float, float]:
    values = [v for _, v in simulate(views, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots, scale=scale).curve]
    return (values[-1] / amount - 1) * 100, max_drawdown_pct([amount, *values]) or 0.0
