"""The sell rule for multibagger holdings: slow on purpose, so a bad day or a weak month doesn't end a trade meant to last years.

Sell when either is met:
- two weekly closes in a row under the 40-week average (about 200 days), counted from the buy on;
- the price trades 25% under the buy: the stop-loss to set on Kite, for the case nobody saw coming.

Bad news is the third reason. It is his decision after reading the filing (news.py), never automatic.
These numbers are judgement, not tested. The live breakout trades keep their own sell rule."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

from app.backtest.signals import ist_day
from app.calls.manage import PositionCall
from app.core.models import Candle
from app.market_calendar import is_trading_day
from app.risk.management import ManagementRules, TargetLeg, TradePlan

MODEL = "multibagger"
STOP_PCT = 25
WEEKS, IN_A_ROW = 40, 2
FULL_PCT, FULL_PCT_SMALL, SMALL_CAP = 10, 5, 2_000  # largest position in % of the account; half of it first


def stop_for(price: float) -> float:
    return round(price * (1 - STOP_PCT / 100), 2)


def full_pct(market_cap: float | None) -> int:
    return FULL_PCT if market_cap and market_cap >= SMALL_CAP else FULL_PCT_SMALL


def plan_for(symbol: str, price: float) -> TradePlan:
    return TradePlan(symbol=symbol, entry=round(price, 2), stop=stop_for(price), targets=[TargetLeg(price=round(price * 100, 2), close_pct=100, label="far limit, not a target")],
                     rules=ManagementRules(stop_mode="leave", exit_on_opposing_choch=False), checklist_done=True, entry_model=MODEL)


def week_over(day: date) -> bool:
    """No session is left in the week of `day`."""
    return not any(is_trading_day(day + timedelta(days=i)) for i in range(1, 7 - day.weekday()))


def weekly_closes(candles: Sequence[Candle]) -> list[tuple[date, float]]:
    """(last session, close) of every finished week."""
    weeks: dict[tuple[int, int], tuple[date, float]] = {}
    for c in candles:
        d = ist_day(c)
        weeks[d.isocalendar()[:2]] = (d, c.close)
    out = list(weeks.values())
    return out if not out or week_over(out[-1][0]) else out[:-1]


def manage(plan: TradePlan, candles: Sequence[Candle], opened: date, held: int, entry_qty: int, avg_price: float, ltp: float) -> PositionCall:
    """The first rule met since the buy stands until the shares are sold."""
    stop = plan.stop if plan.entry_model == MODEL else stop_for(plan.entry)  # a trade opened on another plan before he put it on the list
    risk = (avg_price - stop) * entry_qty
    base = dict(symbol=plan.symbol, quantity=held, entry_quantity=entry_qty, avg_price=avg_price, ltp=ltp, plan_id=plan.id, entry=plan.entry, stop=stop,
                initial_stop=stop, rule=MODEL, as_of=candles[-1].ts if candles else None, open_r=round((ltp - avg_price) * held / risk, 2) if risk > 0 else None)
    weeks = weekly_closes(candles)
    closes = [c for _, c in weeks]
    average = lambda i: sum(closes[i + 1 - WEEKS:i + 1]) / WEEKS if i + 1 >= WEEKS else None
    if closes and (line := average(len(closes) - 1)):
        base["average"] = round(line, 2)
    under, sold = 0, None
    for i, (day, close) in enumerate(weeks):
        if day < opened:
            continue
        line = average(i)
        under = under + 1 if line and close < line else 0
        if under >= IN_A_ROW:
            sold = (day, line)
            break
    hit = next((ist_day(c) for c in candles if ist_day(c) > opened and c.low <= stop), None)
    if hit and (sold is None or hit <= sold[0]):
        return PositionCall(**base, action="exit", headline=f"Exit {held} shares: stop {stop:,.2f} was hit", exit_reason="stop", book_quantity=held,
                            detail=f"Price fell {STOP_PCT}% under your buy on {hit:%d %b}. If Kite has not sold it yet, sell now.")
    if sold:
        return PositionCall(**base, action="exit", headline=f"Sell all {held} shares at the next open", exit_reason="average", book_quantity=held,
                            detail=f"It closed under its {WEEKS}-week average two weeks in a row, on {sold[0]:%d %b} under {sold[1]:,.2f}. The long rise is over.")
    if "average" not in base:
        detail = f"Under {WEEKS} weeks of prices, so only the stop-loss applies for now."
    elif under:
        detail = f"Last week closed under the {WEEKS}-week average of {base['average']:,.2f}. One more weekly close under it is the sign to sell."
    else:
        detail = f"Daily ups and downs don't matter here. It is sold after two weekly closes under its {WEEKS}-week average of {base['average']:,.2f}."
    return PositionCall(**base, action="hold", headline=f"Hold. Stop {stop:,.2f}", detail=detail)
