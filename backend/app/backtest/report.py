"""One strategy test: the period and its warnings, the replay (simulate.py) and the numbers shown on the Test tab.

- Net profit: what the account gained after all charges, with open trades valued at their last close.
- CAGR: (end / start) ^ (365 / days) - 1; not shown under 90 days, where it only magnifies noise.
- Max drawdown: the largest fall from a peak of the account's daily closing value.
- A win is a closed trade that made money after its charges. R = the money risked on that trade at the buy.
- Profit factor: money won / money lost over closed trades. Expectancy: average R per closed trade, after charges.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from app.backtest.charges import Charges
from app.backtest.simulate import Trade, risk_pct_of, simulate
from app.report.report import cagr_pct, max_drawdown_pct
from app.risk.rules import RiskParams

MIN_CAGR_DAYS = 90
HISTORY_SLACK_DAYS = 10  # holidays around the start of the stored history
STEP_LABEL = {"bias": "Trend unclear", "levels": "No clear levels", "time": "Wrong time", "trap": "Not a real sweep of a key level",
              "confirmation": "No strong move up after the dip", "entry": "Price never pulled back to the buy zone", "risk": "Reward too small",
              "phase": "Stock in a falling phase", "zone": "Buy zone broken or worn out", "late": "Price ran away"}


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
    reason: str  # stop | breakeven | trail | target | choch | open
    exits: list[dict]


class Point(BaseModel):
    date: str
    value: float
    drawdown: float  # % below the peak so far
    nifty: float | None = None  # the starting amount held in the Nifty 50


class Month(BaseModel):
    month: str
    pnl: float
    pct: float


class Count(BaseModel):
    label: str
    count: int


class TestResult(BaseModel):
    status: Literal["ok", "preparing"] = "ok"
    message: str = ""  # while preparing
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
    cagr_pct: float | None = None
    max_drawdown_pct: float | None = None
    max_drawdown_rs: float = 0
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
    dips: int = 0  # sweeps below a key level that were checked
    stopped_at: list[Count] = []
    curve: list[Point] = []
    months: list[Month] = []
    rows: list[TradeRow] = []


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


def run_test(bundle: dict, months: int, universe: str, amount: float, params: RiskParams | None = None) -> TestResult:
    """`bundle`: what the backtest job saved (jobs/backtest.py). ValueError when there is nothing to replay."""
    p = params or RiskParams()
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
    data_from = date.fromisoformat(min(s["first"] for s in stocks))
    days = [d for d in all_days if d > want.isoformat()]
    warnings = _warnings(stocks, months, want, data_from, days)
    if len(days) < 2:
        raise ValueError("Not enough sessions stored for this period yet.")

    r = simulate(stocks, days, amount, p)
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
    out.max_drawdown_pct = max_drawdown_pct([amount, *values])
    _curve(out, r.curve, nifty, all_days)
    out.rows = sorted((_row(t, r.marks.get(t.symbol) if t.closed is None else None, days[-1]) for t in r.trades), key=lambda x: (x.opened, x.symbol), reverse=True)
    _trade_stats(out)

    stopped: dict[str, int] = {}
    for s in stocks:
        for d, (_, why) in s["setups"].items():
            if days[0] <= d <= days[-1]:
                out.dips += 1
                if why:
                    stopped[why] = stopped.get(why, 0) + 1
    out.stopped_at = [Count(label=STEP_LABEL.get(k, k), count=n) for k, n in sorted(stopped.items(), key=lambda x: -x[1])]
    return out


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
