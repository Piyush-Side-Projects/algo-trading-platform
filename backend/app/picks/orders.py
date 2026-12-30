"""How much of tonight's buys to place, from the real Kite account. Ten places of 10% each, half of that for the first three months, at
most three stocks of one theme, and no new buys after the account fell 15% from its peak until he has looked at it. A bonus or split
notice takes one of the ten places with at most ₹10,000."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel

from app.backtest.charges import buy_charges
from app.backtest.simulate import fit
from app.calls.breakout import next_session
from app.calls.sizing import LOG_IN, KiteBalance, rupees
from app.market_calendar import CLOSE, OPEN
from app.picks import exits
from app.picks.themes import theme_of
from app.picks.timing import CLOSING
from app.risk.gate import RiskGate

IST = timezone(timedelta(hours=5, minutes=30))
PLACES, PLACE_PCT = 10, 10.0
HALF_DAYS = 91
A_THEME = 3
PAUSE = 0.15
NOTICE_MONEY = 10_000
OVERPAY = 0.05  # the open this far over the evening's close is skipped


class BuyOrder(BaseModel):
    symbol: str
    rank: int
    model: str = exits.MODEL
    # buy = place it; login = the share count needs Kite; the rest say why not
    state: Literal["buy", "login", "held", "full", "theme", "spare", "paused", "blocked", "skip", "no_money", "over"]
    why: str = ""
    session: str  # the day it is for
    close: float  # the evening's price
    price: float  # the price the shares are worked out at: live in market hours, else `close`
    stop: float
    highest: float  # the limit: don't pay more than this
    ask: bool = False  # the day price (timing.py) is asked: `highest`, on `session`. False = buy at the open
    closing: bool = False  # it wasn't filled by 3:10 PM: buy near the close, whatever the price
    target: float | None = None
    shares: int | None = None
    amount: float | None = None
    risk: float | None = None  # what is lost when the stop-loss is hit
    pct: float | None = None  # of the account, as the rules have it
    ways: list[str] = []  # how the trade ends


def is_buy(row: dict) -> bool:
    return row.get("list") == "opportunity"


def plan(rows: list[dict], gate: RiskGate, bal: KiteBalance | None, now: datetime, account: dict, live: dict[str, float] | None = None) -> list[BuyOrder]:
    """`rows`: the scan, sorted out (rules.sort_out). `account`: company.account, with its peak already moved up to `bal`."""
    calls, live, out = [r for r in rows if is_buy(r)], live or {}, []
    if not calls:
        return out
    params, clock = gate.params, gate.clock
    session = next_session(date.fromisoformat(calls[0]["day"]))
    opens, closes = (datetime.combine(session, t, IST) for t in (OPEN, CLOSE))
    at = max(now, opens)  # a loss limit hit today doesn't stop tomorrow's buy
    gate.clock = lambda: at
    gate.params = params.model_copy(update={"max_new_trades_day": 0})  # counted below: a buy over it can wait a day
    try:
        guard = gate.guard()
        blocked = next((x.reason for x in (gate.risk_status(), guard, gate.tilt()) if x.blocked), "")
    finally:
        gate.clock, gate.params = clock, params
    room = params.max_new_trades_day - guard.new_trades_today if params.max_new_trades_day else math.inf
    held = [p.symbol for p in gate.positions() if (t := gate.open_plan_for(p.symbol)) and t.entry_model in exits.MODELS]
    themes = [theme_of(s) for s in held]
    free, taken = bal.cash + sum(bal.ordered.get(r["symbol"], 0.0) for r in calls) if bal else 0.0, len(held)  # the order he placed for a buy is that buy's own money
    half = (now.astimezone(IST).date() - date.fromisoformat(account["start"])).days < HALF_DAYS
    pct = min(PLACE_PCT * (0.5 if half else 1), params.max_position_pct)
    paused = bool(bal and account.get("peak") and bal.equity <= account["peak"] * (1 - PAUSE))
    for n, r in enumerate(calls, 1):
        sym, model = r["symbol"], exits.NOTICE if r.get("notice") else exits.MODEL
        close, price, theme = r["close"], live.get(r["symbol"]) or r["close"], r.get("theme") or ""
        ask = (r.get("buy") or {}).get("price")
        closing = bool(ask) and datetime.combine(session, CLOSING, IST) <= now <= closes
        if ask and not closing:
            price = min(price, ask)
        o = BuyOrder(symbol=sym, rank=n, model=model, state="buy", session=session.isoformat(), close=close, price=price, stop=exits.stop_for(price, model),
                     highest=price if closing else ask or round(close * (1 + OVERPAY), 2), ask=bool(ask), closing=closing, target=exits.target_for(price) if model == exits.NOTICE else None,
                     ways=exits.NOTICE_WAYS if model == exits.NOTICE else exits.WAYS)
        out.append(o)
        if gate.held(sym) > 0 or bal and sym in bal.held:
            o.state, o.why = "held", "You already hold it."
        elif now > closes:
            o.state, o.why = "over", f"This buy was for {session:%d %b}. Tonight's check says if it still is one."
        elif paused:
            o.state, o.why = "paused", f"The account is {PAUSE:.0%} under its peak of {rupees(account['peak'])}. No new buys until you have looked at why."
        elif blocked:
            o.state, o.why = "blocked", blocked
        elif price > o.highest:
            o.state, o.why = "skip", f"Price ran past ₹{o.highest:,.2f}, {OVERPAY:.0%} over the evening's close. Don't chase it."
        elif taken >= PLACES:
            o.state, o.why = "full", f"All {PLACES} places are taken. It needs one to be sold."
        elif model == exits.MODEL and theme and themes.count(theme) >= A_THEME:
            o.state, o.why = "theme", f"You already have {A_THEME} stocks of one theme: {theme}."
        elif room <= 0:
            o.state, o.why = "spare", f"{params.max_new_trades_day} new trades a day is your limit. If it still passes tonight, it comes up again."
        if o.state != "buy":
            continue
        if bal is None:
            o.state, o.why = "login", LOG_IN
        elif bal.equity <= 0:
            o.state, o.why = "no_money", "No money in the Kite account."
            continue
        else:
            money = bal.equity * pct / 100 if model == exits.MODEL else min(NOTICE_MONEY, bal.equity * PLACE_PCT / 100)
            full = math.floor(money / price)
            shares = min(full, fit(free, price))
            if full <= 0:
                o.state, o.why = "no_money", f"One share costs more than the {rupees(money)} this trade gets."
                continue
            if shares * 2 < full:
                o.state, o.why = "no_money", "Free cash pays for less than half of the planned shares."
                continue
            o.shares, o.amount, o.risk, o.pct = shares, shares * price, shares * (price - o.stop), round(money / bal.equity * 100, 2)
            free -= o.amount + buy_charges(o.amount).total
        taken, room = taken + 1, room - 1
        if model == exits.MODEL:
            themes.append(theme)
    return out


def shares_of(o: BuyOrder) -> str:
    return f"{o.shares:,} {'share' if o.shares == 1 else 'shares'}"


def closing_text(go: list[BuyOrder]) -> tuple[str, str]:
    """The 3:10 PM reminder: one for all buys that aren't filled."""
    each = "; ".join(o.symbol + (f": {shares_of(o)}, about {rupees(o.amount)}" if o.shares else "") for o in go)
    return (f"Buy near the close: {', '.join(o.symbol for o in go)}",
            f"{each}. If your limit order isn't filled, change it to a market order on Kite before 3:30 PM. No order yet? Place a market buy now. "
            f"Then set the stop-loss {exits.STOP:.0%} under the price you paid." + ("" if go[0].shares else f" {LOG_IN}"))


def buy_text(o: BuyOrder, row: dict) -> tuple[str, str]:
    """Title and body of a buy alert: how much, why now, and every way out."""
    day = f"{date.fromisoformat(o.session):%d %b}"
    wrong = f" Wrong if: {row['wrong_if'][0].lower()}{row['wrong_if'][1:]}" if row.get("wrong_if") else ""
    if o.ask:
        title = f"Buy {o.symbol} at ₹{o.highest:,.2f} on {day}" + (f": {shares_of(o)}, {rupees(o.amount)}" if o.shares else "")
        how = (f"Set a limit buy order at ₹{o.highest:,.2f} on Kite for that day. If it isn't filled by 3:10 PM, the app reminds you to buy near the close. "
               f"Once it is bought, set the stop-loss {exits.STOP:.0%} under the price you paid.")
        return title, " ".join(x for x in ("" if o.shares else o.why, how, *o.ways[1:]) if x) + wrong
    title = f"Buy {rupees(o.amount)} of {o.symbol} at the open: {shares_of(o)}" if o.shares else f"Buy {o.symbol} at the open on {day}"
    how = f"Buy it at the market open on {day}, not above ₹{o.highest:,.2f}, then set the stop-loss at ₹{o.stop:,.2f} on Kite" + (f" and a sell order at ₹{o.target:,.2f}." if o.target else ".")
    return title, " ".join(x for x in ("" if o.shares else o.why, row.get("reason") or "", how, *o.ways[0 if o.model == exits.NOTICE else 1:]) if x) + wrong
