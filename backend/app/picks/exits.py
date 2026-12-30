"""A trade of the live setup from its call to its sale. Every way out is known before the buy, and the first one met closes the trade:

- the stop-loss, 20% under the buy price;
- the best close since the buy less 25%;
- 60 sessions (3 months) without being 5% up;
- a yearly profit that no longer grows, in NSE's own figures.

What would prove the company wrong stays his decision: the app shows the line and alerts on bad filings.

Selling on a high RSI was tested and left out: at 75 it cut the profit from 74% to 20%, because it sells the few big winners early.

A bonus or split notice is a short trade: out at 8% up, 5% down, or on the fifth session."""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from app.backtest.signals import ist_day
from app.calls.breakout import next_session
from app.calls.manage import PositionCall
from app.core.models import Candle
from app.risk.management import ManagementRules, TargetLeg, TradePlan

MODEL, NOTICE = "strong", "notice"
MODELS = (MODEL, NOTICE)
STOP, TRAIL, WAIT, WAIT_UP = 0.20, 0.25, 60, 0.05
NOTICE_STOP, NOTICE_TARGET, NOTICE_DAYS = 0.05, 0.08, 5
LATE_SESSIONS = 5  # a buy this many sessions after its call still follows it
SPLIT = 0.75  # candles this far under the price paid were adjusted for a split or bonus since

WAYS = [f"Stop-loss {STOP:.0%} under your buy price.", f"Sell if it closes {TRAIL:.0%} under its best close since you bought.",
        f"Sell after 3 months ({WAIT} sessions) if it is not {WAIT_UP:.0%} up.", "Sell if its yearly profit stops growing."]
NOTICE_WAYS = [f"Sell at {NOTICE_TARGET:.0%} up.", f"Stop-loss {NOTICE_STOP:.0%} under your buy price.", f"Sell on the fifth session, whatever the price."]


def stop_for(price: float, model: str = MODEL) -> float:
    return round(price * (1 - (NOTICE_STOP if model == NOTICE else STOP)), 2)


def target_for(price: float) -> float:
    return round(price * (1 + NOTICE_TARGET), 2)


def plan_for(symbol: str, price: float, model: str = MODEL) -> TradePlan:
    """From the price paid, not the evening's: the exits are counted from it."""
    last = TargetLeg(price=target_for(price), close_pct=100, label="target") if model == NOTICE else TargetLeg(price=round(price * 100, 2), close_pct=100, label="far limit, not a target")
    return TradePlan(symbol=symbol, entry=round(price, 2), stop=stop_for(price, model), targets=[last], rules=ManagementRules(stop_mode="leave", exit_on_opposing_choch=False),
                     checklist_done=True, entry_model=model)


def call_for_buy(calls: list[dict], symbol: str, bought: date) -> dict | None:
    """The newest call of this setup a buy can belong to."""
    for c in calls:
        if c.get("symbol") != symbol or c.get("model") not in MODELS:
            continue
        day, n = date.fromisoformat(c["as_of"]), 0
        if c.get("until") and day < bought <= date.fromisoformat(c["until"]):  # calls before 30 Dec 2026: a lower price was asked, for this long
            return c
        while day < bought and n <= LATE_SESSIONS:
            day, n = next_session(day), n + 1
        if 1 <= n <= LATE_SESSIONS:
            return c
    return None


def manage(plan: TradePlan, candles: Sequence[Candle], opened: date, held: int, entry_qty: int, avg_price: float, ltp: float,
           half_year: float | None = None, split: float = 1.0) -> PositionCall:
    """`half_year`: growth of the yearly profit over the last 6 months (profits.py), None when NSE gives none. The first way out that
    was met stands until the shares are sold. `split`: what splits and bonuses since the buy multiply its price by."""
    notice = plan.entry_model == NOTICE
    first = next((i for i, c in enumerate(candles) if ist_day(c) >= opened), None)
    scale = 1.0
    if first is not None and split < 1 and candles[first].high < plan.entry * (1 + split) / 2:  # else the candles aren't adjusted yet
        scale = split
    elif first is not None and candles[first].high < plan.entry * SPLIT:  # the price paid is from before a split or bonus
        scale = candles[first].open / plan.entry
    paid, stop = avg_price * scale, round(plan.stop * scale, 2)
    risk = (avg_price - plan.stop) * entry_qty
    base = dict(symbol=plan.symbol, quantity=held, entry_quantity=entry_qty, avg_price=round(paid, 2), ltp=ltp, plan_id=plan.id, entry=round(plan.entry * scale, 2), stop=stop,
                initial_stop=stop, target=round(plan.targets[-1].price * scale, 2) if notice else None, rule=plan.entry_model, as_of=candles[-1].ts if candles else None,
                open_r=round((ltp - paid) / scale * held / risk, 2) if risk > 0 else None)
    if first is None:
        return PositionCall(**base, action="hold", headline=f"Hold. Stop {stop:,.2f}", detail="Bought today. Its exits are checked every evening after the close.")
    sell = lambda reason, head, why: PositionCall(**base, action="exit", headline=head, exit_reason=reason, book_quantity=held, detail=why)
    best, last = 0.0, len(candles) - 1
    for i in range(first, last + 1):
        c, day, n = candles[i], ist_day(candles[i]), i - first + 1
        when = "at the next open" if i == last else "now"
        if c.low <= stop:
            return sell("stop", f"Exit {held} shares: stop {stop:,.2f} was hit", f"Price traded at the stop-loss on {day:%d %b}. If Kite has not sold it yet, sell now.")
        if notice:
            if c.high >= base["target"]:
                return sell("target", f"Exit {held} shares: target {base['target']:,.2f} reached", f"It was {NOTICE_TARGET:.0%} up on {day:%d %b}. If Kite has not sold it yet, sell now.")
            if n >= NOTICE_DAYS - (i == last):  # said the evening before, so it can be sold on the fifth session
                return sell("time_stop", f"Sell all {held} shares {when}", f"The notice had {NOTICE_DAYS} sessions to work. It ends here, whatever the price.")
            continue
        best = max(best, c.close)
        if c.close <= best * (1 - TRAIL):
            return sell("trail", f"Sell all {held} shares {when}", f"On {day:%d %b} it closed at {c.close:,.2f}, {TRAIL:.0%} under its best close of {best:,.2f} since you bought.")
        if n == WAIT and c.close < paid * (1 + WAIT_UP):
            return sell("time_stop", f"Sell all {held} shares {when}", f"Three months after the buy it is not {WAIT_UP:.0%} up. The money can work elsewhere.")
    if not notice and half_year is not None and half_year <= 0:
        return sell("results", f"Sell all {held} shares at the next open", f"Its yearly profit is {abs(half_year):.0%} lower than 6 months ago. The growth it was bought for is over.")
    if notice:
        left = NOTICE_DAYS - (last - first + 1)
        return PositionCall(**base, action="hold", headline=f"Hold. Stop {stop:,.2f}", detail=f"Sell at {base['target']:,.2f}, or in {left} {'session' if left == 1 else 'sessions'}.")
    line, gone = best * (1 - TRAIL), last - first + 1
    parts = [f"Sell if it closes under {line:,.2f}, {TRAIL:.0%} below its best close."] if line > stop else []
    if gone < WAIT:
        parts.append(f"It has {WAIT - gone} sessions left to be {WAIT_UP:.0%} up." if candles[last].close < paid * (1 + WAIT_UP) else f"It is {candles[last].close / paid - 1:.0%} up after {gone} {'session' if gone == 1 else 'sessions'}.")
    return PositionCall(**base, action="hold", headline=f"Hold. Stop {stop:,.2f}", detail=" ".join(parts) or f"It is {candles[last].close / paid - 1:.0%} up.")
