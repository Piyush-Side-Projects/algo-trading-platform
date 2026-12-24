"""A held stock falls: stay or get out?

- `dips`: every evening on which a stock that had been above its 50-day average for a while closes under it, split by how it did
  against the Nifty 50 and its sector over the last 20 sessions (strong.AGAINST) and by the market, with what followed. This
  doesn't depend on any setup.
- `exits`: the same buys with different ways to sell, side by side: the largest fall next to the Nifty's over the same days,
  what became of the stocks after they were sold, and what the trading cost.
- `holds`: is a close under the 50-day average an early warning worth acting on, when the slow exit is the 40-week average? The
  breakout buys, each on its own with the same money and the 25% stop-loss of a multibagger, sold in four ways.
"""
from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable
from statistics import median, quantiles

from pydantic import BaseModel

from app.backtest.charges import buy_charges, sell_charges
from app.backtest.exits import IN_A_ROW
from app.backtest.report import SLIPPAGE_PCT, Fall, largest_fall, views_of
from app.backtest.rules import BY_KEY
from app.backtest.simulate import Result, Trade, simulate
from app.backtest.strong import KNOWN, LAGS_NIFTY, LAGS_SECTOR, NIFTY_DOWN, average
from app.risk.rules import RiskParams

HELD = 10  # sessions above the average before a close under it counts as a dip
FOLLOW, SOON, MOVE = 60, 20, 0.10
POSITION = 10_000  # rupees, for the cost of getting out and in again
LAGS = LAGS_NIFTY | LAGS_SECTOR
KINDS = [
    ("Weaker than the Nifty 50 and its sector", lambda x: x & LAGS == LAGS),
    ("Weaker than one of the two", lambda x: 0 < x & LAGS < LAGS),
    ("As strong as both", lambda x: not x & LAGS),
]
# buy and market -> the ways to sell that are compared
COMPARED = {("lead", "nifty50"): ("avg50", "weak50", "alone50", "half50", "week40"),
            ("high10", "nifty20"): ("avg50", "weak50", "half50", "week40"), ("surge", "all"): ("avg50", "weak50", "half50", "week40"),
            ("momw", "checks"): ("rank", "weak"), ("momw", "sector"): ("rank", "weak", "cash200", "cash50")}


class DipKind(BaseModel):
    label: str
    market_up: bool  # the Nifty 50 above its 50-day average that evening
    cases: int
    back_pct: float | None  # rose MOVE above the next open before it fell MOVE under it, within FOLLOW sessions
    fell_pct: float | None  # the other way round; the rest did neither
    higher_pct: float | None  # closed above that open again within SOON sessions: buying back costs more than it was sold for
    after_pct: float | None  # the average change after FOLLOW sessions
    low_pct: float | None  # the average lowest point on the way
    first_half_pct: float | None  # back_pct in each half
    second_half_pct: float | None


class HoldRow(BaseModel):
    """The breakout buys sold in one way. Each buy counts the same, whatever the money; buys still open count at the last close."""
    key: str
    label: str
    buys: int
    average_pct: float  # after charges and slippage
    middle_pct: float
    won_pct: float
    first_half_pct: float | None  # average_pct of the buys in each half
    second_half_pct: float | None
    worst_pct: float  # 1 in 10 did worse than this
    days: int  # sessions held on average
    open: int


class ExitRow(BaseModel):
    key: str
    buy: str
    sell: str
    trades: int
    return_pct: float
    first_half_pct: float
    second_half_pct: float
    fall: Fall | None
    cost: float  # rupees: charges, and slippage on what was bought or sold at the open or at a stop
    sold: int  # sales other than at a target, with FOLLOW sessions after them or an outcome
    back_pct: float | None  # of those: back_pct and fell_pct as above, from the sale price
    fell_pct: float | None
    stayed: float  # rupees those shares would have gained (or lost) in the FOLLOW sessions after the sale


def swap_pct() -> float:
    """What selling and buying back costs, in % of a POSITION."""
    return round((buy_charges(POSITION).total + sell_charges(POSITION).total) / POSITION * 100 + 2 * SLIPPAGE_PCT, 2)


def _pct(a: int, b: int) -> float | None:
    return round(a / b * 100, 1) if b else None


def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 1) if xs else None


def first_move(s: dict, i: int, price: float) -> bool | None:
    """From session i on: +MOVE before -MOVE? The fall counts when one candle has both. None when neither came."""
    for j in range(i, min(i + FOLLOW, len(s["c"]))):
        if s["l"][j] <= price * (1 - MOVE):
            return False
        if s["h"][j] >= price * (1 + MOVE):
            return True
    return None


def dips(stocks: list[dict], days: list[str]) -> list[DipKind]:
    middle = days[len(days) // 2]
    seen: dict[tuple[int, bool], list[tuple]] = {}
    for s in stocks:
        c, o, a = s["c"], s["o"], average(s["c"], 50)
        above = 0
        for i, d in enumerate(s["days"][:-1]):
            if a[i] is None or c[i] >= a[i]:
                above += a[i] is not None
                continue
            was, above = above, 0
            if was < HELD or not s["signs"][i] & KNOWN or not days[0] <= d <= days[-1]:
                continue
            x, p, end = s["against"][i], o[i + 1], i + 1 + FOLLOW
            move, whole = first_move(s, i + 1, p), end <= len(c)
            if move is None and not whole:
                continue
            kind = next(n for n, (_, fits) in enumerate(KINDS) if fits(x))
            seen.setdefault((kind, not x & NIFTY_DOWN), []).append(
                (d >= middle, move, max(c[i + 1:i + 1 + SOON]) > p, (c[end - 1] / p - 1) * 100 if whole else None, (min(s["l"][i + 1:end]) / p - 1) * 100 if whole else None))
    out = []
    for (kind, up), rows in sorted(seen.items(), key=lambda x: (not x[0][1], x[0][0])):
        back = lambda xs: _pct(sum(r[1] is True for r in xs), len(xs))
        out.append(DipKind(label=KINDS[kind][0], market_up=up, cases=len(rows), back_pct=back(rows), fell_pct=_pct(sum(r[1] is False for r in rows), len(rows)),
                           higher_pct=_pct(sum(r[2] for r in rows), len(rows)), after_pct=_mean([r[3] for r in rows if r[3] is not None]),
                           low_pct=_mean([r[4] for r in rows if r[4] is not None]), first_half_pct=back([r for r in rows if not r[0]]), second_half_pct=back([r for r in rows if r[0]])))
    return out


HOLD_STOP = 0.75
HOLD_WAYS = (("avg50", "All at the 50-day break"), ("half50", "Half at the 50-day break, the rest at the 40-week break"),
             ("weak50", "All at the 50-day break, only if weaker than the Nifty and its sector"), ("week40", "Wait for the 40-week break"))


def _hold(s: dict, i: int, a50: list[float | None]) -> dict[str, tuple[float, int, bool]] | None:
    """Bought at the open of session i -> way to sell -> (% made before costs, last session, still open), and "break": the first
    50-day break, if there was one before the slow exit."""
    o, c, buy = s["o"], s["c"], s["o"][i]
    stop, end, weeks = buy * HOLD_STOP, len(c) - 1, 0
    fast = weak = None
    slow: tuple[float, int, bool] = (c[end], end, True)
    for j in range(i, len(c)):
        if j > i and s["l"][j] <= stop or j == i and s["l"][j] <= stop < o[j]:
            slow = (min(stop, o[j]), j, False)
            break
        if j == end:
            break
        if a50[j] is not None and c[j] < a50[j]:
            fast = fast or (o[j + 1], j + 1, False)
            if s["against"][j] & LAGS == LAGS:
                weak = weak or (o[j + 1], j + 1, False)
        week = s["weeks"].get(s["days"][j])
        if week is not None:
            weeks = weeks + 1 if week else 0
        if weeks >= IN_A_ROW:
            slow = (o[j + 1], j + 1, False)
            break
    made = lambda x: ((x[0] / buy - 1) * 100, x[1], x[2])
    out = {"week40": made(slow), "avg50": made(fast or slow), "weak50": made(weak or slow)}
    first, rest = out["avg50"], out["week40"]
    out["half50"] = ((first[0] + rest[0]) / 2, rest[1], rest[2])
    return out | ({"break": made(fast)} if fast else {})


def holds(stocks: list[dict], days: list[str], market: dict[str, int]) -> tuple[list[HoldRow], float | None, int]:
    """(a row for each of HOLD_WAYS, how often selling at the 50-day break beat waiting, breaks). A stock is bought again only
    after the slowest way has sold it, so every way has the same buys."""
    middle, rows, better, breaks = days[len(days) // 2], [], 0, 0
    for s, v in zip(stocks, views_of(stocks, BY_KEY["lead.avg50.nifty50"], days[0], market)):
        a50, free = average(s["c"], 50), 0
        for d in sorted(v["signals"]):
            i = bisect_left(s["days"], d) + 1
            if not days[0] <= d or i >= len(s["c"]) or i <= free:
                continue
            got = _hold(s, i, a50)
            free = got["week40"][1]
            rows.append((d >= middle, i, got))
            if "break" in got:
                breaks += 1
                better += got["break"][0] > got["week40"][0]
    out, cost = [], swap_pct()
    for key, label in HOLD_WAYS if len(rows) > 1 else ():
        made = [(half, got[key][0] - cost) for half, _, got in rows]
        values, each = [x for _, x in made], lambda h: _mean([x for half, x in made if half == h])
        out.append(HoldRow(key=key, label=label, buys=len(rows), average_pct=_mean(values), middle_pct=round(median(values), 1), won_pct=_pct(sum(x > 0 for x in values), len(values)),
                           first_half_pct=each(False), second_half_pct=each(True), worst_pct=round(quantiles(values, n=10, method="inclusive")[0], 1),
                           days=round(sum(got[key][1] - i for _, i, got in rows) / len(rows)), open=sum(got[key][2] for _, _, got in rows)))
    return out, _pct(better, breaks), breaks


def _cost(r: Result) -> float:
    traded = sum(t.shares * t.entry + sum(x["shares"] * x["price"] for x in t.exits if x["reason"] not in ("t1", "target")) for t in r.trades)
    return round(r.charges.total + traded * SLIPPAGE_PCT / 100)


def after_sales(trades: list[Trade], by: dict[str, dict]) -> tuple[int, int, int, float]:
    """(sales, came back, fell on, rupees staying would have made)"""
    sold = back = fell = 0
    stayed = 0.0
    for t in trades:
        s = by[t.symbol]
        for x in t.exits:
            if x["reason"] in ("t1", "target"):
                continue
            i = bisect_left(s["days"], x["date"]) + 1
            move, whole = first_move(s, i, x["price"]), i + FOLLOW <= len(s["c"])
            if move is None and not whole:
                continue
            sold, back, fell = sold + 1, back + (move is True), fell + (move is False)
            stayed += x["shares"] * (s["c"][min(i + FOLLOW, len(s["c"])) - 1] - x["price"])
    return sold, back, fell, round(stayed)


def exits(stocks: list[dict], days: list[str], amount: float, p: RiskParams, market: dict[str, int], nifty: dict[str, float],
          views: Callable = views_of) -> list[ExitRow]:
    by = {s["symbol"]: s for s in stocks}
    out = []
    for (buy, check), ways in COMPARED.items():
        for way in ways:
            rule = BY_KEY[f"{buy}.{way}.{check}"]
            r = simulate(views(stocks, rule, days[0], market), days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
            values = [v for _, v in r.curve]
            mid = values[len(values) // 2 - 1]
            sold, back, fell, stayed = after_sales(r.trades, by)
            name = rule.label.split(", ")
            out.append(ExitRow(key=rule.key, buy=", ".join([*name[:-2], name[-1]]), sell=name[-2], trades=len(r.trades), return_pct=round((values[-1] / amount - 1) * 100, 1),
                               first_half_pct=round((mid / amount - 1) * 100, 1), second_half_pct=round((values[-1] / mid - 1) * 100, 1),
                               fall=largest_fall(amount, r.curve, nifty), cost=_cost(r), sold=sold, back_pct=_pct(back, sold), fell_pct=_pct(fell, sold), stayed=stayed))
    return out
