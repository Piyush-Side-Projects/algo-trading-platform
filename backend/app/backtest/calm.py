"""Can the live setup be made easier to live with: fewer failed trades, smaller and fewer losing months, less in charges (lab.py, for the job's log)?

Every remedy is one idea with one plain setting, first alone and then in a few mixes chosen beforehand. All of them are shown,
whatever they do to the return. One replay hangs on a few big winners and on which call got the money, so each remedy also runs with
the evening's calls in random orders (the same orders for all), and `without5_pct` is the return without its 5 best trades.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from statistics import fmean, median

from pydantic import BaseModel

from app.backtest.regimes import gauges
from app.backtest.report import SLIPPAGE_PCT, views_of
from app.backtest.rules import RuleSet
from app.backtest.simulate import Care, Result, RiskParams, simulate
from app.report.report import max_drawdown_pct

ORDERS = 30
WORST = 4  # months looked at one by one


@dataclass(frozen=True)
class Way:
    care: Care | None = None
    risk: tuple[float, float] = (1.0, 1.0)  # share of the usual risk while recent breakouts work, and while they don't
    halve: bool = True  # half risk after 2 losses in a row, as live


GAUGE = (1.5, 0.5)
WAYS = {
    "live": Way(),
    # taking profit, or protecting it
    "half at 1R": Way(Care(book_r=1)), "half at 2R": Way(Care(book_r=2)), "all at 2R": Way(Care(book_r=2, book_part=1)), "all at 3R": Way(Care(book_r=3, book_part=1)),
    "even at 1R": Way(Care(even_r=1)), "even at 2R": Way(Care(even_r=2)), "out after 10 days under": Way(Care(slow=10)),
    # fewer buys at the same time
    "3 buys a week": Way(Care(week_buys=3)), "5 unproven": Way(Care(unproven=5)), "3 unproven": Way(Care(unproven=3)),
    "pause after 4 losses": Way(Care(pause=4)), "stop at -3% a month": Way(Care(month_pct=3)),
    # the size
    "8 stocks, double size": Way(Care(most_open=8), (2.0, 2.0)), "no half risk after losses": Way(halve=False), "breakouts rule": Way(risk=GAUGE),
    # together
    "rule + 5 unproven": Way(Care(unproven=5), GAUGE), "rule + 3 a week": Way(Care(week_buys=3), GAUGE), "rule + half at 2R": Way(Care(book_r=2), GAUGE),
    "rule + 5 unproven + half at 2R": Way(Care(unproven=5, book_r=2), GAUGE), "rule + 5 unproven + even at 2R": Way(Care(unproven=5, even_r=2), GAUGE),
    "rule + 5 unproven + stop at -3%": Way(Care(unproven=5, month_pct=3), GAUGE), "rule + 8 stocks, double size": Way(Care(most_open=8), (3.0, 1.0)),
}


class CalmRow(BaseModel):
    way: str
    return_pct: float
    first_half_pct: float
    second_half_pct: float
    fall_pct: float
    trades: int  # closed ones
    won_pct: float
    streak: int  # most losses in a row
    losing_months: int
    worst_month_pct: float
    charges: float
    without5_pct: float
    # the middle of the random orders: return, losing months, worst month, share of trades won
    random: list[float]
    better_pct: int  # how often it earned more than the live setup with the same order
    calmer_pct: int  # how often its worst month was better


class BadMonth(BaseModel):
    month: str
    change_pct: float
    nifty_pct: float | None
    buys: int  # in the month
    lost: int  # trades closed at a loss in it
    young: int  # of them, bought at most 15 sessions before
    lost_money: float
    busiest: int  # most buys in any 5 sessions, from 10 sessions before the month until its end


class Calm(BaseModel):
    months: list[str] = []
    live: list[float] = []  # each month's change
    nifty: list[float | None] = []
    ways: list[CalmRow] = []
    bad: list[BadMonth] = []


def monthly(curve: list[tuple[str, float]], start: float) -> dict[str, float]:
    ends: dict[str, float] = {}
    for d, x in curve:
        ends[d[:7]] = x
    out, last = {}, start
    for m, x in ends.items():
        out[m], last = (x / last - 1) * 100, x
    return out


def _net(t) -> float | None:
    return None if t.closed is None else t.gross(0) - t.charges.total


def _streak(trades: list) -> int:
    most = now = 0
    for t in sorted((t for t in trades if t.closed), key=lambda t: t.closed):
        now = now + 1 if _net(t) < 0 else 0
        most = max(most, now)
    return most


def _numbers(r: Result, amount: float, mid: int) -> dict:
    values, months = [x for _, x in r.curve], monthly(r.curve, amount)
    closed = [x for t in r.trades if (x := _net(t)) is not None]
    every = sorted((t.gross(r.marks.get(t.symbol, 0.0)) - t.charges.total for t in r.trades), reverse=True)
    return {"return_pct": (values[-1] / amount - 1) * 100, "first_half_pct": (values[mid - 1] / amount - 1) * 100, "second_half_pct": (values[-1] / values[mid - 1] - 1) * 100,
            "fall_pct": max_drawdown_pct([amount, *values]) or 0.0, "trades": len(closed), "won_pct": 100 * sum(x > 0 for x in closed) / len(closed) if closed else 0.0, "streak": _streak(r.trades),
            "losing_months": sum(x < -0.05 for x in months.values()), "worst_month_pct": min(months.values()), "charges": r.charges.total, "without5_pct": (values[-1] - amount - sum(every[:5])) / amount * 100}


def _bad(r: Result, days: list[str], live: dict[str, float], index: dict[str, float]) -> list[BadMonth]:
    place = {d: i for i, d in enumerate(days)}
    out = []
    for m in sorted(sorted(live, key=live.get)[:WORST]):
        span = [place[d] for d in days if d[:7] == m]
        buys = [place[t.opened] for t in r.trades]
        lost = [t for t in r.trades if t.closed and t.closed[:7] == m and _net(t) < 0]
        out.append(BadMonth(month=m, change_pct=round(live[m], 1), nifty_pct=round(index[m], 1) if m in index else None, buys=sum(t.opened[:7] == m for t in r.trades), lost=len(lost),
                            young=sum(place[t.closed] - place[t.opened] <= 15 for t in lost), lost_money=round(sum(_net(t) for t in lost)),
                            busiest=max(sum(i <= b < i + 5 for b in buys) for i in range(max(0, span[0] - 10), span[-1] + 1))))
    return out


def run(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], nifty: dict[str, float], rule: RuleSet, orders: int = ORDERS) -> Calm:
    views, mid = views_of(stocks, rule, days[0], market), len(days) // 2
    if None in views or not nifty:
        return Calm()
    works = gauges(stocks, days, market, nifty)["working"]
    rnd = random.Random(7)
    shuffled = [[{**v, "signals": {d: [*x[:6], rnd.random()] for d, x in v["signals"].items()}} for v in views] for _ in range(orders)]

    def replay(vs: list[dict], way: Way) -> Result:
        risk = {d: way.risk[0] if works.get(d, True) else way.risk[1] for d in days}
        params = p if way.halve else p.model_copy(update={"halve_after_losses": 0})
        return simulate(vs, days, amount, params, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots, scale=(risk, {d: min(1.0, x) for d, x in risk.items()}, set()), care=way.care)

    out, base = Calm(), []
    for name, way in WAYS.items():
        got = replay(views, way)
        luck = [_numbers(replay(vs, way), amount, mid) for vs in shuffled]
        if name == "live":
            base = luck
            live = monthly(got.curve, amount)
            known = [(d, x) for d, x in sorted(nifty.items()) if days[0] <= d <= days[-1]]
            index = monthly(known, max(((d, x) for d, x in nifty.items() if d < days[0]), default=known[0])[1])
            out.months, out.live, out.nifty = list(live), [round(x, 1) for x in live.values()], [round(index[m], 1) if m in index else None for m in live]
            out.bad = _bad(got, days, live, index)
        n = {k: x if isinstance(x, int) else round(x, 1) for k, x in _numbers(got, amount, mid).items()}
        out.ways.append(CalmRow(way=name, **n, random=[round(median(x[k] for x in luck), 1) for k in ("return_pct", "losing_months", "worst_month_pct", "won_pct")] if luck else [],
                                better_pct=round(100 * fmean(x["return_pct"] > b["return_pct"] for x, b in zip(luck, base))) if luck else 0,
                                calmer_pct=round(100 * fmean(x["worst_month_pct"] > b["worst_month_pct"] for x, b in zip(luck, base))) if luck else 0))
    return out
