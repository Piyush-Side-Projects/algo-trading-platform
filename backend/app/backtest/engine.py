"""Simple bar-by-bar backtester: long-only, one symbol, fills at signal close.
Kept separate from the paper broker so either can be redesigned independently."""
from datetime import datetime

from pydantic import BaseModel

from app.core.models import Candle, Side
from app.risk.sizing import fixed_fraction
from app.strategies.base import Strategy


class Trade(BaseModel):
    entry_ts: datetime
    entry_price: float
    exit_ts: datetime | None = None
    exit_price: float | None = None
    quantity: int
    pnl: float | None = None


class EquityPoint(BaseModel):
    ts: datetime
    equity: float
    close: float


class BacktestResult(BaseModel):
    symbol: str
    strategy: str
    params: dict[str, float]
    starting_cash: float
    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    win_rate_pct: float
    trades: list[Trade]
    equity_curve: list[EquityPoint]


def run_backtest(strategy: Strategy, symbol: str, candles: list[Candle],
                 starting_cash: float, position_fraction: float = 1.0,
                 cost_bps: float = 0.0) -> BacktestResult:
    by_ts = {s.ts: s for s in strategy.generate_signals(symbol, candles)}
    cash, qty = starting_cash, 0
    open_trade: Trade | None = None
    trades: list[Trade] = []
    curve: list[EquityPoint] = []
    fee = cost_bps / 10_000

    for c in candles:
        sig = by_ts.get(c.ts)
        if sig and sig.side == Side.BUY and qty == 0:
            q = fixed_fraction(cash / (1 + fee), c.close, position_fraction)
            if q > 0:
                cash -= q * c.close * (1 + fee)
                qty = q
                open_trade = Trade(entry_ts=c.ts, entry_price=c.close, quantity=q)
        elif sig and sig.side == Side.SELL and qty > 0 and open_trade:
            cash += qty * c.close * (1 - fee)
            open_trade.exit_ts, open_trade.exit_price = c.ts, c.close
            open_trade.pnl = round((c.close - open_trade.entry_price) * qty
                                   - fee * qty * (c.close + open_trade.entry_price), 2)
            trades.append(open_trade)
            open_trade, qty = None, 0
        curve.append(EquityPoint(ts=c.ts, equity=round(cash + qty * c.close, 2), close=c.close))

    if open_trade:
        trades.append(open_trade)  # still open at the end

    final = curve[-1].equity if curve else starting_cash
    peak, mdd = starting_cash, 0.0
    for p in curve:
        peak = max(peak, p.equity)
        mdd = max(mdd, (peak - p.equity) / peak)
    closed = [t for t in trades if t.pnl is not None]
    wins = sum(1 for t in closed if t.pnl > 0)
    return BacktestResult(
        symbol=symbol, strategy=strategy.name, params=strategy.p, starting_cash=starting_cash,
        final_equity=final, total_return_pct=round((final / starting_cash - 1) * 100, 2),
        max_drawdown_pct=round(mdd * 100, 2),
        win_rate_pct=round(wins / len(closed) * 100, 2) if closed else 0.0,
        trades=trades, equity_curve=curve)
