"""One strategy test: the period and its warnings, the replay (simulate.py) and the numbers shown on the Test tab.

- Net profit: what the account gained after all charges, with open trades valued at their last close.
- CAGR: (end / start) ^ (365 / days) - 1; not shown under 90 days, where it only magnifies noise.
- XIRR: the yearly return of the money while it was in stocks, from every buy and sale on its day (as Zerodha Console works
  it out). It is above the CAGR when part of the account sat in cash, and is not shown under 90 days either.
- Max drawdown: the largest fall from a peak of the account's daily closing value.
- A win is a closed trade that made money after its charges. R = the money risked on that trade at the buy.
- Profit factor: money won / money lost over closed trades. Expectancy: average R per closed trade, after charges.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from app.backtest import rallies
from app.backtest.charges import Charges
from app.backtest.rules import AGAINST, BY_KEY, LONG, NEEDS, RANKINGS, RuleSet
from app.backtest.signals import view
from app.backtest.simulate import Result, Trade, risk_pct_of, simulate
from app.backtest.strong import BIT, CASH, ENTRIES, ranking
from app.config import settings
from app.report.report import cagr_pct, max_drawdown_pct
from app.risk.rules import RiskParams

MIN_CAGR_DAYS = 90
SLIPPAGE_PCT = 0.1  # how much worse than the shown price a market order fills, each way
HISTORY_SLACK_DAYS = 10  # holidays around the start of the stored history
MIN_XIRR_DAYS = 90
# What the tab shows next to the live setup: the live buys sold later, then other ways to trade.
COMPARED: list[tuple[str, str, str]] = [
    ("lead.week40.nifty50", "Live buys, held longer", "The same buys. Sold at the stop-loss, or after two weekly closes in a row under the 40-week average (about 200 days)."),
    ("lead.week40.sector", "Rising sectors, held longer", "The same breakouts, bought only in rising sectors instead of a rising Nifty. Sold like the row above."),
    ("surge.weak50.all", "Jump on volume", "Any stock that rises 4% or more on twice its usual volume, in any market. Sold like the live setup."),
    ("momw.rank.checks", "Weekly momentum", "Each week the 10 steadiest risers, a tenth of the money each, while the Nifty, most stocks and the sector rise. Sold when a stock drops below 20th place."),
    ("now", "Old 7-step rules", "What live calls followed before the live setup."),
]
# The indices the setups are measured against (jobs/backtest.py reads their closes, by NSE's name).
INDEXES = [("nifty50", "Nifty 50"), ("nifty500", "Nifty 500"), ("midcap150", "Nifty Midcap 150"), ("smallcap250", "Nifty Smallcap 250"), ("momentum30", "Nifty200 Momentum 30")]


class TradeRow(BaseModel):
    symbol: str
    opened: str
    closed: str | None
    entry: float
    exit: float | None  # average sale price
    shares: int
    invested: float
    gross: float
    charges: float
    net: float
    result_r: float
    days_held: int
    reason: str  # stop | breakeven | trail | target | choch | average | rank | cash | open
    exits: list[dict]


class Point(BaseModel):
    date: str
    value: float
    drawdown: float  # % below the peak so far
    nifty: float | None = None  # the starting amount held in the Nifty 50


class Line(BaseModel):
    """The starting amount over the days of `curve`, in one setup or index."""
    key: str
    label: str
    index: bool = False
    values: list[int | None]


class Month(BaseModel):
    month: str
    pnl: float
    pct: float


class Count(BaseModel):
    label: str
    count: int


class RuleRow(BaseModel):
    """One rule set over the same period, stocks and amount."""
    key: str
    label: str
    about: str
    trades: int
    win_rate_pct: float | None
    net_profit: float
    return_pct: float
    first_half_pct: float  # the return in each half of the period: a change that only works in one half is luck
    second_half_pct: float
    max_drawdown_pct: float | None
    expectancy_r: float | None
    rallies_bought: int  # a buy order would have filled during the rise
    late_pct: float | None = None  # how much of those rises was already over at the buy, on average
    rallies_traded: int = 0  # bought with the money and limits of the account
    avg_win: float | None = None  # rupees, closed trades
    avg_loss: float | None = None
    open_profit: float = 0  # part of net_profit that is in trades still open
    full_risk_pct: float | None = None  # the return without the rule that halves the risk after losses in a row (lab.py)
    calls: int = 0
    no_money: int = 0  # calls not bought for lack of money
    needed_win_pct: float | None = None  # the win rate at which these wins and losses cancel out
    first_half_trades: int = 0
    cagr_pct: float | None = None
    xirr_pct: float | None = None


class Fall(BaseModel):
    """The largest fall from a peak, next to the Nifty 50 over the same days."""
    pct: float
    start: str
    end: str
    nifty_pct: float | None


class TestResult(BaseModel):
    status: Literal["ok", "preparing"] = "ok"
    message: str = ""  # while preparing
    updating: str = ""  # a newer result is on its way
    stocks_ready: int = 0
    stocks_total: int = 0
    as_of: str | None = None
    start: str | None = None
    end: str | None = None
    days: int = 0
    universe: str = ""
    stocks: int = 0
    amount: float = 0
    risk_pct: float = 0
    warnings: list[str] = []
    end_value: float = 0
    net_profit: float = 0
    return_pct: float = 0
    cagr_pct: float | None = None  # the whole account, idle cash included
    xirr_pct: float | None = None  # the money in stocks only: every buy and sale on its day, open trades at the last close
    max_drawdown_pct: float | None = None
    max_drawdown_rs: float = 0
    fall: Fall | None = None
    nifty_return_pct: float | None = None
    gross_profit: float = 0
    charges: Charges = Charges()
    charges_total: float = 0
    trades: int = 0
    open_trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate_pct: float | None = None
    avg_win: float | None = None
    avg_loss: float | None = None
    avg_win_r: float | None = None
    avg_loss_r: float | None = None
    best: float | None = None
    worst: float | None = None
    profit_factor: float | None = None
    expectancy_r: float | None = None
    losing_streak: int = 0
    avg_days_held: float | None = None
    exposure_pct: float = 0
    calls: int = 0
    unfilled: int = 0
    no_money: int = 0
    blocked: int = 0
    curve: list[Point] = []
    months: list[Month] = []
    rows: list[TradeRow] = []
    rules: str = ""
    rules_label: str = ""
    live: str = ""  # the rule set live calls follow
    compare: list[RuleRow] = []  # the live setup, then COMPARED
    indexes: list[RuleRow] = []  # INDEXES, bought on the first day and held
    lines: list[Line] = []


def largest_fall(amount: float, curve: list[tuple[str, float]], nifty: dict[str, float]) -> Fall | None:
    if not curve:
        return None
    top_day, top = curve[0][0], amount
    worst = (0.0, "", "")
    for d, v in curve:
        if v >= top:
            top_day, top = d, v
        worst = min(worst, ((v / top - 1) * 100, top_day, d))
    pct, a, b = worst
    if not pct:
        return None
    known = sorted(nifty)  # a special session can be missing for the Nifty: its last close before it then
    at = lambda d: nifty[known[i - 1]] if (i := bisect_right(known, d)) else None
    was, then = at(a), at(b)
    return Fall(pct=round(pct, 1), start=a, end=b, nifty_pct=round((then / was - 1) * 100, 1) if was and then else None)


def months_back(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - n, 12)
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m + 1, day)
        except ValueError:
            continue
    raise AssertionError


def _fmt(d: str | date) -> str:
    return f"{date.fromisoformat(d) if isinstance(d, str) else d:%d %b %Y}"


def _row(t: Trade, mark: float | None, end: str) -> TradeRow:
    gross, ch = t.gross(mark or 0), t.charges.total
    sold = t.shares - t.left
    return TradeRow(symbol=t.symbol, opened=t.opened, closed=t.closed, entry=round(t.entry, 2), exit=round(t.proceeds / sold, 2) if sold else None,
                    shares=t.shares, invested=round(t.entry * t.shares, 2), gross=round(gross, 2), charges=round(ch, 2), net=round(gross - ch, 2),
                    result_r=round((gross - ch) / t.risk, 2), days_held=(date.fromisoformat(t.closed or end) - date.fromisoformat(t.opened)).days,
                    reason=t.reason or "open", exits=t.exits)


def period(bundle: dict, months: int, universe: str) -> tuple[list[dict], list[str], list[str]]:
    """(the index's stocks, the sessions of the last `months`, all stored sessions). ValueError when there is nothing to
    replay."""
    isins = bundle["indices"].get(universe)
    if not isins:
        raise ValueError("This index's stock list isn't stored yet: it loads with the next evening run.")
    stocks = [s for i in isins if (s := bundle["stocks"].get(i)) and s["days"]]
    if not stocks:
        raise ValueError("No daily candles are stored for this index yet.")
    nifty: dict[str, float] = bundle.get("nifty") or {}
    # Sessions: days most of the index traded, so one stock's stray bar never makes a session.
    seen: dict[str, int] = {}
    for s in stocks:
        for d in s["days"]:
            seen[d] = seen.get(d, 0) + 1
    all_days = sorted(d for d in seen if d in nifty or seen[d] >= max(1, len(stocks) // 4))
    if not all_days:
        raise ValueError("No daily candles are stored for this index yet.")
    end = date.fromisoformat(all_days[-1])
    want = months_back(end, months)
    days = [d for d in all_days if d > want.isoformat()]
    if len(days) < 2:
        raise ValueError("Not enough sessions stored for this period yet.")
    return stocks, days, all_days


def views_of(stocks: list[dict], rule: RuleSet, since: str, market: dict[str, int]) -> list[dict | None]:
    """Every stock with the calls of one rule set, without those on evenings its market filter doesn't allow."""
    if rule.exit in AGAINST and any("against" not in s for s in stocks):  # saved by older code
        return [None]
    if rule.exit in LONG and any("weeks" not in s for s in stocks):
        return [None]
    if rule.calls_from in RANKINGS:
        out = ranking(stocks, market, rule.calls_from == "momw", CASH.get(rule.exit, 0)) if all("score" in s for s in stocks) else [None]
    else:
        missing = rule.calls_from in ENTRIES and any("strong" in s and rule.calls_from not in s["strong"] for s in stocks)  # saved by older code
        out = [None] if missing else [view(s, rule.key, since) for s in stocks]
    if rule.market == "all" or None in out:
        return out
    need = sum(BIT[x] for x in NEEDS[rule.market])
    if "sector" not in NEEDS[rule.market]:
        return [{**v, "signals": {d: x for d, x in v["signals"].items() if market.get(d, 0) & need == need}} for v in out]
    return [{**v, "signals": {d: x for d, x in v["signals"].items() if v["signs"][bisect_left(v["days"], d)] & need == need}} for v in out]


def run_test(bundle: dict, months: int, universe: str, amount: float, params: RiskParams | None = None, rules: str = "") -> TestResult:
    """`bundle`: what the backtest job saved (jobs/backtest.py). `rules`: the rule set to replay (rules.py), the live one
    when empty. ValueError when there is nothing to replay."""
    rules = rules or settings.live_rule
    p = params or RiskParams()
    stocks, days, all_days = period(bundle, months, universe)
    nifty, market = bundle.get("nifty") or {}, bundle.get("market") or {}
    end = date.fromisoformat(days[-1])
    warnings = _warnings(stocks, months, months_back(end, months), date.fromisoformat(min(s["first"] for s in stocks)), days)
    rule, views = BY_KEY[rules], views_of(stocks, BY_KEY[rules], days[0], market)
    if None in views:
        raise ValueError(f"{rule.label} is still being worked out for each stock.")
    r = simulate(views, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
    out = TestResult(as_of=bundle.get("as_of"), start=days[0], end=days[-1], days=(end - date.fromisoformat(days[0])).days, universe=universe,
                     stocks=len(stocks), amount=amount, risk_pct=risk_pct_of(p), warnings=warnings, charges=Charges(**{k: round(v, 2) for k, v in r.charges.model_dump().items()}),
                     charges_total=round(r.charges.total, 2), calls=r.calls, unfilled=r.unfilled, no_money=r.no_money, blocked=r.blocked,
                     exposure_pct=r.exposure_pct, stocks_ready=bundle.get("stocks_ready", 0), stocks_total=bundle.get("stocks_total", 0))
    values = [v for _, v in r.curve]
    out.end_value = values[-1]
    out.net_profit = round(values[-1] - amount, 2)
    out.gross_profit = round(out.net_profit + r.charges.total, 2)
    out.return_pct = round((values[-1] / amount - 1) * 100, 2)
    out.cagr_pct = cagr_pct(amount, values[-1], out.days) if out.days >= MIN_CAGR_DAYS else None
    out.xirr_pct = _xirr_of(r, days)
    out.max_drawdown_pct = max_drawdown_pct([amount, *values])
    out.fall = largest_fall(amount, r.curve, nifty)
    _curve(out, r.curve, nifty, all_days)
    out.rows = sorted((_row(t, r.marks.get(t.symbol) if t.closed is None else None, days[-1]) for t in r.trades), key=lambda x: (x.opened, x.symbol), reverse=True)
    _trade_stats(out)
    out.rules, out.rules_label, out.live = rules, compared(rule)[0], settings.live_rule
    if all("rules" in s for s in stocks):
        for x in [BY_KEY[settings.live_rule], *(BY_KEY[k] for k, _, _ in COMPARED if k != settings.live_rule)]:
            values: list[float] = []
            if row := rule_row(x, stocks, days, amount, p, [], market, values):
                row.label, row.about = compared(x)
                out.compare.append(row)
                out.lines.append(Line(key=row.key, label=row.label, values=[round(v) for v in values]))
    for key, name in INDEXES:
        _index(out, key, name, nifty if key == "nifty50" else (bundle.get("indexes") or {}).get(key) or {}, days)
    return out


def _index(out: TestResult, key: str, name: str, closes: dict[str, float], days: list[str]) -> None:
    """The starting amount in an index from the close before the first day on. Left out without that close."""
    known = sorted(d for d in closes if d <= days[-1])
    i = bisect_left(known, days[0])
    if not i or (date.fromisoformat(days[0]) - date.fromisoformat(known[i - 1])).days > HISTORY_SLACK_DAYS or known[-1] < days[-6 if len(days) > 5 else 0]:
        return
    base = closes[known[i - 1]]
    values = [out.amount * closes[known[bisect_right(known, d) - 1]] / base for d in days]
    mid, pct = values[len(values) // 2 - 1], lambda a, b: round((b / a - 1) * 100, 2)
    year = cagr_pct(out.amount, values[-1], out.days)
    out.indexes.append(RuleRow(key=key, label=name, about="Bought on the first day and held, without dividends or costs.", trades=0, win_rate_pct=None, net_profit=round(values[-1] - out.amount, 2),
                               return_pct=pct(out.amount, values[-1]), first_half_pct=pct(out.amount, mid), second_half_pct=pct(mid, values[-1]), max_drawdown_pct=max_drawdown_pct([out.amount, *values]),
                               expectancy_r=None, rallies_bought=0, cagr_pct=year, xirr_pct=year))
    out.lines.append(Line(key=key, label=name, index=True, values=[round(v) for v in values]))


def compared(rule: RuleSet) -> tuple[str, str]:
    """(name, what it does) on the Test tab."""
    if rule.key == settings.live_rule:
        return "Live setup", rule.about
    return next(((name, about) for k, name, about in COMPARED if k == rule.key), (rule.label, rule.about))


def xirr(flows: dict[str, float]) -> float | None:
    """The yearly rate, in %, at which money paid out (-) and received (+) on these days cancels out."""
    if not flows or min(flows.values()) >= 0 or max(flows.values()) <= 0:
        return None
    first = date.fromisoformat(min(flows))
    at = [((date.fromisoformat(d) - first).days / 365, v) for d, v in flows.items()]
    worth = lambda rate: sum(v / (1 + rate) ** y for y, v in at)
    lo, hi = -0.99, 100.0
    if worth(lo) * worth(hi) > 0:
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if worth(lo) * worth(mid) > 0 else (lo, mid)
    return round(lo * 100, 2)


def _xirr_of(r: Result, days: list[str]) -> float | None:
    if (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days < MIN_XIRR_DAYS:
        return None
    left = sum(t.left * r.marks[t.symbol] for t in r.trades if t.closed is None)
    return xirr({**r.traded, days[-1]: r.traded.get(days[-1], 0.0) + left})


def rule_row(rule: RuleSet, stocks: list[dict], days: list[str], amount: float, p: RiskParams, found: list[tuple[dict, rallies.Rally]],
             market: dict[str, int], curve: list[float] | None = None) -> RuleRow | None:
    """curve: filled with the account's value on each day."""
    views = views_of(stocks, rule, days[0], market)
    if None in views:  # not worked out yet
        return None
    signals = {v["symbol"]: v["signals"] for v in views}
    r = simulate(views, days, amount, p, rule.min_rr, rule.exit, SLIPPAGE_PCT, rule.slots)
    values = [v for _, v in r.curve]
    if curve is not None:
        curve.extend(values)
    t = TestResult(rows=[_row(x, r.marks.get(x.symbol) if x.closed is None else None, days[-1]) for x in r.trades])
    _trade_stats(t)
    mid = values[len(values) // 2 - 1]
    pct = lambda a, b: round((b / a - 1) * 100, 2)
    # the share of closed trades that must win for the average win to pay for the average losses, in rupees: small trades
    # count little here, as they do in the profit
    need = round(-t.avg_loss / (t.avg_win - t.avg_loss) * 100, 1) if t.avg_win and t.avg_loss else None
    fills = ((x, rallies.filled(s, signals[s["symbol"]], x, rule.min_rr)) for s, x in found)
    late = [min(100.0, max(0.0, (got[1] - x.low) / (x.high - x.low) * 100)) for x, got in fills if got]
    bought: dict[str, list[str]] = {}
    for x in r.trades:
        bought.setdefault(x.symbol, []).append(x.opened)
    return RuleRow(key=rule.key, label=rule.label, about=rule.about, trades=t.trades, win_rate_pct=t.win_rate_pct, net_profit=round(values[-1] - amount, 2),
                   return_pct=pct(amount, values[-1]), first_half_pct=pct(amount, mid), second_half_pct=pct(mid, values[-1]),
                   max_drawdown_pct=max_drawdown_pct([amount, *values]), expectancy_r=t.expectancy_r,
                   rallies_bought=len(late), late_pct=round(sum(late) / len(late), 0) if late else None,
                   rallies_traded=sum(any(s["days"][x.lo] < d <= s["days"][x.hi] for d in bought.get(s["symbol"], ())) for s, x in found),
                   avg_win=t.avg_win, avg_loss=t.avg_loss, open_profit=round(sum(x.net for x in t.rows if not x.closed), 2), calls=r.calls, no_money=r.no_money, needed_win_pct=need, xirr_pct=_xirr_of(r, days),
                   cagr_pct=cagr_pct(amount, values[-1], (date.fromisoformat(days[-1]) - date.fromisoformat(days[0])).days), first_half_trades=sum(x.opened <= days[len(days) // 2 - 1] for x in r.trades))


def _warnings(stocks: list[dict], months: int, want: date, data_from: date, days: list[str]) -> list[str]:
    """The year of candles before the test starts, which the trend and levels are read from."""
    need = months_back(want, 12)
    span = {3: "3 month", 6: "6 month", 12: "1 year", 24: "2 year"}.get(months, f"{months} month")
    if data_from > need + timedelta(days=HISTORY_SLACK_DAYS):
        out = [f"A {span} test needs candles from {_fmt(need)} (1 year before it starts). Stored candles start on {_fmt(data_from)}, "
               "so the early part runs on too little history and can miss or misread calls."]
        if days and date.fromisoformat(days[0]) > want + timedelta(days=HISTORY_SLACK_DAYS):
            out.append(f"There are no candles before {_fmt(days[0])}, so the test starts there.")
        return out
    short = sum(1 for s in stocks if date.fromisoformat(s["first"]) > need + timedelta(days=HISTORY_SLACK_DAYS))
    if short:
        return [f"{short} of {len(stocks)} stocks have less than 1 year of candles before the test starts (new listings, or a split). "
                "Their early calls are less reliable."]
    return []


def _curve(out: TestResult, curve: list[tuple[str, float]], nifty: dict[str, float], all_days: list[str]) -> None:
    before = next((nifty[d] for d in reversed(all_days) if d < curve[0][0] and d in nifty), None)
    base = before or next((nifty[d] for d, _ in curve if d in nifty), None)  # both start from the close before day one
    peak, worst_rs, last = out.amount, 0.0, None
    for d, v in curve:
        peak = max(peak, v)
        worst_rs = max(worst_rs, peak - v)
        n = nifty.get(d)
        last = n or last
        out.curve.append(Point(date=d, value=v, drawdown=round((v / peak - 1) * 100, 2), nifty=round(out.amount * n / base, 2) if n and base else None))
    out.max_drawdown_rs = round(worst_rs, 2)
    if base and last:
        out.nifty_return_pct = round((last / base - 1) * 100, 2)
    prev, cur = out.amount, {}
    for d, v in curve:
        cur[d[:7]] = v
    for m, v in cur.items():
        out.months.append(Month(month=m, pnl=round(v - prev, 2), pct=round((v / prev - 1) * 100, 2) if prev else 0.0))
        prev = v


def _trade_stats(out: TestResult) -> None:
    done = sorted((t for t in out.rows if t.closed), key=lambda t: (t.closed, t.opened, t.symbol))
    out.trades, out.open_trades = len(out.rows), len(out.rows) - len(done)
    if not done:
        return
    wins, losses = [t for t in done if t.net > 0], [t for t in done if t.net <= 0]
    mean = lambda xs: round(sum(xs) / len(xs), 2) if xs else None
    out.wins, out.losses, out.win_rate_pct = len(wins), len(losses), round(len(wins) / len(done) * 100, 1)
    out.avg_win, out.avg_loss = mean([t.net for t in wins]), mean([t.net for t in losses])
    out.avg_win_r, out.avg_loss_r = mean([t.result_r for t in wins]), mean([t.result_r for t in losses])
    out.best, out.worst = max(t.net for t in done), min(t.net for t in done)
    lost = -sum(t.net for t in losses)
    out.profit_factor = round(sum(t.net for t in wins) / lost, 2) if lost > 0 else None
    out.expectancy_r, out.avg_days_held = mean([t.result_r for t in done]), mean([t.days_held for t in done])
    run = 0
    for t in done:
        run = run + 1 if t.net <= 0 else 0
        out.losing_streak = max(out.losing_streak, run)
