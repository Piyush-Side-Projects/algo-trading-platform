"""The live setup: strong stocks that break out while the market rises.

It is a rule set of the Test tab (settings.live_rule, app/backtest/rules.py) and runs on the test's own code, so live calls and
the test can't drift apart: the buys come from backtest/strong.py through report.views_of, the share count from
simulate.shares_for, and the sale from backtest/exits.average_exit.

- read_market: every evening, from the stored Daily candles of all index stocks at once: tonight's buys, how far the other
  stocks are (the checks), and how each stock did next to the Nifty 50 and its sector, which the sell rule needs later.
- plan_orders: tonight's buys in the test's order (strongest first), sized from the real Kite account.
- manage: an open trade bought on one of these calls. The stop-loss never moves and there is no target.

Trades from before, bought on the old 7-step calls or adopted from Kite, keep their own plan (calls/manage.py).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from pydantic import BaseModel

from app.backtest import strong
from app.backtest.charges import buy_charges
from app.backtest.exits import AVERAGE, average_at, average_exit
from app.backtest.report import views_of
from app.backtest.rules import BY_KEY, RuleSet
from app.backtest.signals import filter_rules, ist_day, tradable
from app.backtest.simulate import fit, highest_buy, shares_for
from app.calls.manage import PositionCall
from app.calls.sizing import LOG_IN, KiteBalance
from app.config import settings
from app.core.models import Candle
from app.market_calendar import CLOSE, OPEN, is_trading_day
from app.risk.gate import RiskGate
from app.risk.management import ManagementRules, TargetLeg, TradePlan
from app.risk.rules import risk_pct_of

IST = timezone(timedelta(hours=5, minutes=30))
MODEL = "breakout"
BUNDLE = "live"  # the name read_market's `against` is stored under (backtest/store.py)
BARS = 300  # Daily bars read per stock: the slowest sign looks back 250
THIN_DAYS = 5  # evenings the price and turnover filter is worked out for; only the last one can give a call
NEAR = 0.97  # Radar: this close to the high it has to break
COVERAGE = 0.9  # no calls when fewer of the stocks have the evening's candle: "strongest" would be read from half the market
LATE_SESSIONS = 5  # a buy this many sessions after its call still gets the call's stop-loss and sell rule
CHECKS = 7


def live_rule() -> RuleSet:
    rule = BY_KEY.get(settings.live_rule)
    if rule is None or rule.calls_from != "lead" or rule.market != "nifty50" or rule.exit not in ("weak50", "alone50", "avg50"):
        raise ValueError(f"ALGO_LIVE_RULE={settings.live_rule}: live calls follow lead.<weak50 | alone50 | avg50>.nifty50")
    return rule


# ---------- the evening ----------

def entry(symbol: str, daily: list[Candle]) -> dict:
    """The last BARS of a stock in the shape backtest/strong.py reads."""
    first = max(0, len(daily) - BARS)
    bars = daily[first:]
    return {"symbol": symbol, "days": [ist_day(c).isoformat() for c in bars], "o": [c.open for c in bars], "h": [c.high for c in bars],
            "l": [c.low for c in bars], "c": [c.close for c in bars], "v": [c.volume for c in bars], "rules": {},
            "thin": [ist_day(daily[t]).isoformat() for t in range(max(first, len(daily) - THIN_DAYS), len(daily)) if not tradable(daily, t)]}


def read_market(stocks: dict[str, dict], nifty: dict[str, float], sectors: dict[str, str], as_of: str,
                others: Sequence[dict] = (), barred: set[str] = frozenset()) -> dict:
    """`stocks`: ISIN -> entry() of every stock of the index. `others`: entries of held stocks outside it, compared with the
    Nifty 50 alone. `barred`: symbols never bought (trade-to-trade, ASM / GSM).

    {"market": the Nifty 50 against its average, "note": why there can be no calls, "rows": symbol -> list, checks and buy,
    "against": symbol -> day -> bits (strong.against)}"""
    rule = live_rule()
    days = sorted(nifty)
    average = average_at([nifty[d] for d in days], len(days) - 1, 50) if len(days) >= 50 else None
    market = {"date": days[-1] if days else None, "nifty": nifty[days[-1]] if days else None,
              "average": round(average, 2) if average else None, "rising": nifty[days[-1]] > average if average else None}
    fresh = [s for s in stocks.values() if s["days"] and s["days"][-1] == as_of]
    note = ""
    if as_of not in nifty or average is None:
        note, market["rising"] = "The Nifty 50 close is missing, so the market can't be checked.", None
    elif len(fresh) < COVERAGE * len(stocks):
        note = f"Only {len(fresh)} of {len(stocks)} stocks have this evening's prices."
    signs = strong.enrich(stocks, nifty, sectors)
    views = views_of(list(stocks.values()), rule, as_of, signs)
    buys = {v["symbol"]: v["signals"][as_of] for v in views if as_of in v["signals"] and v["symbol"] not in barred} if not note else {}
    ranks = strong._ranks({as_of: {k: s["c"][-1] / s["c"][-64] for k, s in stocks.items() if s["days"] and s["days"][-1] == as_of and len(s["c"]) >= 64}})[as_of] if fresh else {}
    order = sorted(buys, key=lambda sym: (-buys[sym][6], sym))
    rows = {s["symbol"]: _row(s, ranks.get(k), market["rising"], buys.get(s["symbol"]), order, s["symbol"] in barred, as_of, note)
            for k, s in stocks.items() if s["days"]}
    index = strong.index_moves(nifty)
    # an evening with prices missing is left out: the sell rule waits for it instead of reading half the market
    judged = lambda s, bits: {d: x for d, x in zip(s["days"], bits) if d in index and not (note and d == as_of)}
    against = {s["symbol"]: judged(s, s["against"]) for s in stocks.values()}
    against.update({s["symbol"]: judged(s, strong.against(s, index, {})) for s in others if s["symbol"] not in against})
    return {"as_of": as_of, "market": market, "note": note, "rows": rows, "against": against}


def keep_past(old: dict | None, new: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    """An evening that was already judged stays as it was, also when the index's stocks change later."""
    before = (old or {}).get("against", {})
    out = {sym: {**days, **{d: x for d, x in before.get(sym, {}).items() if d in days}} for sym, days in new.items()}
    return {**{sym: days for sym, days in before.items() if sym not in new}, **out}


def _rs(x: float) -> str:
    return f"₹{x:,.2f}"


def _row(s: dict, rank: float | None, rising: bool | None, buy: list | None, order: list[str], barred: bool, as_of: str, note: str) -> dict:
    """One stock's checks tonight, in the words the app shows, and the list it belongs on."""
    c, h, lo, v = s["c"], s["h"], s["l"], s["v"]
    if len(c) < strong.MIN_BARS + 1 or s["days"][-1] != as_of or rank is None:
        why = "No price for this evening." if s["days"][-1] != as_of else f"New listing: {len(c)} sessions of prices, {strong.MIN_BARS + 1} are needed."
        return {"list": "universe", "passed": 0, "checks": [], "reason": why}
    close, a50 = c[-1], average_at(c, len(c) - 1, 50)
    high = max(h[-1 - strong.HIGH_DAYS:-1])
    usual = sum(v[-21:-1]) / 20
    volume = v[-1] / usual if usual else 0.0
    place = (close - lo[-1]) / (h[-1] - lo[-1]) if h[-1] > lo[-1] else 0.0
    times, spot = f"{math.floor(volume * 10 + 1e-9) / 10:g}x", f"{math.floor(place * 100 + 1e-9)}%"  # rounded down, so a miss never reads as a pass
    risk = strong.STOP_ATR * strong.average(strong.true_ranges(h, lo, c), 14)[-1]
    thin, wide = as_of in s["thin"], risk > strong.MAX_RISK * close
    rules = filter_rules()
    checks = [
        ("strong", rank >= strong.LEAD_RS, f"Rose more than {math.floor(rank * 100 + 1e-9)}% of stocks over 3 months ({strong.LEAD_RS:.0%} needed)"),
        ("trend", close > a50, f"Closed {'above' if close > a50 else 'under'} its 50-day average of {_rs(a50)}"),
        ("high", close > high, f"Closed {'above' if close > high else 'under'} its 20-day high of {_rs(high)}"),
        ("volume", volume >= strong.LEAD_VOLUME, f"Volume {times} its usual ({strong.LEAD_VOLUME:g}x needed)"),
        ("close", place >= strong.LEAD_CLOSE, f"Closed {spot} of the way up the day's range ({strong.LEAD_CLOSE:.0%} needed)"),
        ("tradable", not (thin or wide or barred),
         "Not allowed: trade-to-trade, or under ASM / GSM surveillance" if barred
         else f"Trades under ₹{rules.min_turnover_cr:g} crore a day, or its price is under ₹{rules.min_price:g}" if thin
         else f"Stop-loss {risk / close:.1%} away ({strong.MAX_RISK:.0%} at most)"),
        ("nifty", bool(rising), "Nifty 50 not checked tonight" if rising is None else f"Nifty 50 {'above' if rising else 'under'} its 50-day average"),
    ]
    ok = {k: x for k, x, _ in checks}
    beat = max(h[-strong.HIGH_DAYS:])  # what tomorrow's close has to be above
    out = {"list": "universe", "passed": sum(ok.values()), "checks": [{"key": k, "ok": x, "text": t} for k, x, t in checks],
           "average": round(a50, 2), "beat": round(beat, 2)}
    base = all(ok[k] for k in ("strong", "trend", "high", "volume", "close", "tradable"))
    if buy:
        _, price, stop, t1, final, day, strength = buy[:7]
        out.update(list="opportunity", reason=f"Broke out on {times} volume.",
                   buy={"rank": order.index(s["symbol"]) + 1, "price": price, "stop": stop, "highest": round(highest_buy(stop, final, live_rule().min_rr), 2),
                        "final": final, "t1": t1, "strength": strength, "day": day})
    elif base:
        out.update(list="radar", reason=f"Broke out, but no buy: {note[0].lower() + note[1:]}" if note else "Broke out, but no buy: the Nifty 50 is under its 50-day average.")
    elif ok["strong"] and ok["trend"] and ok["tradable"] and close >= NEAR * beat:
        missed = [k for k in ("volume", "close") if not ok[k]] if ok["high"] else []
        out.update(list="radar", reason=f"Closed above its 20-day high, but {'on low volume' if 'volume' in missed else 'not near the top of the day'}." if missed
                   else f"Needs a close above {_rs(beat)} on {strong.LEAD_VOLUME:g}x volume.")
    else:
        out["reason"] = next((t for _, x, t in checks if not x), "") + "."
    return out


# ---------- tonight's buys, sized ----------

class BuyOrder(BaseModel):
    symbol: str
    rank: int  # strongest first: the order the test buys in
    # buy = place it; login = the share count needs Kite; spare = only if one before it can't be bought; the rest say why not
    state: Literal["buy", "login", "spare", "held", "blocked", "skip", "no_money", "over"]
    why: str = ""
    session: str  # the day whose open it is for
    close: float  # the evening's price it was planned at
    price: float  # the price the shares are worked out at: live in market hours, else `close`
    stop: float
    highest: float  # don't pay more than this
    shares: int | None = None
    amount: float | None = None
    risk: float | None = None
    risk_pct: float | None = None
    risk_money: float | None = None
    cut: str = ""  # what made it fewer shares than the risk allows


def next_session(day: date) -> date:
    day += timedelta(days=1)
    while not is_trading_day(day):
        day += timedelta(days=1)
    return day


def plan_orders(rows: list[dict], gate: RiskGate, bal: KiteBalance | None, now: datetime, live: dict[str, float] | None = None) -> list[BuyOrder]:
    """What to do with each buy of the last scan. `live`: last prices, in market hours."""
    calls = sorted((r for r in rows if r.get("buy")), key=lambda r: r["buy"]["rank"])
    if not calls:
        return []
    p, live = gate.params, live or {}
    session = next_session(date.fromisoformat(calls[0]["buy"]["day"]))
    opens, closes = (datetime.combine(session, t, IST) for t in (OPEN, CLOSE))
    # The personal rules as they will stand when the buy is made: a loss limit hit today doesn't stop tomorrow's buy.
    clock, at = gate.clock, max(now, opens)
    gate.clock = lambda: at
    gate.params = p.model_copy(update={"max_new_trades_day": 0})  # counted below: a buy over it is a spare, not refused
    try:
        limits, guard, tilt = gate.risk_status(), gate.guard(), gate.tilt()
    finally:
        gate.clock, gate.params = clock, p
    blocked = next((x.reason for x in (limits, guard, tilt) if x.blocked), "")
    room = p.max_new_trades_day - guard.new_trades_today if p.max_new_trades_day else math.inf
    pct = min(risk_pct_of(p), guard.max_risk_pct_now if guard.max_risk_pct_now is not None else 100) * tilt.risk_factor
    free, out = bal.cash if bal else 0.0, []
    for r in calls:
        b, sym = r["buy"], r["symbol"]
        price = live.get(sym) or b["price"]
        o = BuyOrder(symbol=sym, rank=b["rank"], state="buy", session=session.isoformat(), close=b["price"], price=price, stop=b["stop"], highest=b["highest"])
        out.append(o)
        if gate.held(sym) > 0 or bal and sym in bal.held:
            o.state, o.why = "held", "You already hold it."
        elif now > closes:
            o.state, o.why = "over", f"This buy was for the open on {session:%d %b}. Don't chase it."
        elif blocked:
            o.state, o.why = "blocked", blocked
        elif price <= b["stop"]:
            o.state, o.why = "skip", "Price is at or under the stop-loss."
        elif price > b["highest"]:
            o.state, o.why = "skip", f"Price ran past {_rs(b['highest'])}: too far from the stop-loss."
        if o.state != "buy":
            continue
        if bal is None:
            o.state, o.why = "login", LOG_IN
        elif bal.equity <= 0:
            o.state, o.why = "no_money", "No money in the Kite account."
            continue
        else:
            o.risk_pct, o.risk_money = round(pct, 3), bal.equity * pct / 100
            full, n = shares_for(bal.equity, free, o.risk_money, p.max_position_pct, b["price"], b["stop"])
            if price != b["price"]:  # as in the test: never more than planned the evening before, fewer when the open is higher
                full = min(full, math.floor(o.risk_money / (price - b["stop"])))
                n = min(full, fit(free, price))
            if full <= 0:
                o.state, o.why = "no_money", "One share is more than your risk or largest-position rule allows."
                continue
            if n <= 0 or n * 2 < full:
                o.state, o.why = "no_money", "Free cash pays for less than half of the planned shares."
                continue
            o.shares, o.amount, o.risk = n, n * price, n * (price - b["stop"])
            by_risk = math.floor(o.risk_money / (price - b["stop"]))
            o.cut = "free cash" if n < full else "the largest-position rule" if full < by_risk and price == b["price"] else ""
            free -= n * price + buy_charges(n * price).total
        if room <= 0:
            o.state, o.why = "spare", f"Spare: {p.max_new_trades_day} new trades a day is the limit. Buy it only if one above can't be bought."
        room -= 1
    return out


# ---------- open trades ----------

def plan_of(symbol: str, call: dict) -> TradePlan:
    b = call["buy"]
    return TradePlan(symbol=symbol, entry=b["price"], stop=b["stop"], targets=[TargetLeg(price=b["final"], close_pct=100, label="far limit, not a target")],
                     rules=ManagementRules(stop_mode="leave", exit_on_opposing_choch=False), checklist_done=True, entry_model=MODEL,
                     exit_rule=call["exit_rule"], rules_version=call["rule"])


def call_for_buy(calls: list[dict], symbol: str, bought: date) -> dict | None:
    """The breakout call a fill belongs to: the newest one from at most LATE_SESSIONS sessions before it."""
    for c in calls:
        if c.get("symbol") != symbol or c.get("model") != MODEL:
            continue
        day, n = date.fromisoformat(c["as_of"]), 0
        while day < bought and n <= LATE_SESSIONS:
            day, n = next_session(day), n + 1
        if 1 <= n <= LATE_SESSIONS:
            return c
    return None


SELL_WHY = {"weak50": "weaker than the Nifty 50 and its sector over 20 days", "alone50": "while the Nifty 50 is above its own", "avg50": ""}
HOLD_WHY = {"weak50": "but not weaker than both the Nifty 50 and its sector, so it is held", "alone50": "but the whole market is weak, so it is held", "avg50": ""}


def manage(plan: TradePlan, candles: Sequence[Candle], opened: date, held: int, entry_qty: int, avg_price: float, ltp: float,
           against: dict[str, int]) -> PositionCall:
    """Walk the evenings since the buy as the test does: the stop first, then the sell rule after the close. The first one that
    was met stands until the shares are sold."""
    exit = plan.exit_rule or live_rule().exit
    closes, stop = [c.close for c in candles], plan.stop
    risk = (avg_price - stop) * entry_qty
    base = dict(symbol=plan.symbol, quantity=held, entry_quantity=entry_qty, avg_price=avg_price, ltp=ltp, plan_id=plan.id, entry=plan.entry,
                stop=stop, initial_stop=stop, rule=MODEL, as_of=candles[-1].ts if candles else None,
                open_r=round((ltp - avg_price) * held / risk, 2) if risk > 0 else None)
    first = next((i for i, c in enumerate(candles) if ist_day(c) >= opened), None)
    if first is None:
        return PositionCall(**base, action="hold", headline=f"Hold. Stop {stop:,.2f}", detail="Bought today. The sell rule is checked every evening after the close.")
    n, above, unread = AVERAGE[exit], False, False
    base["average"] = round(average_at(closes, len(candles) - 1, n), 2)
    for i in range(first, len(candles)):
        day = ist_day(candles[i])
        if candles[i].low <= stop:
            return PositionCall(**base, action="exit", headline=f"Exit {held} shares: stop {stop:,.2f} was hit", exit_reason="stop", book_quantity=held,
                                detail=f"Price traded at the stop-loss on {day:%d %b}. If Kite has not sold it yet, sell now.")
        x = against.get(day.isoformat())
        unread = x is None and exit != "avg50"
        sell, above = average_exit(exit, closes, i, i == first, above, x or 0)
        if sell and not unread:
            when = "at the next open" if i == len(candles) - 1 else "now"
            why = SELL_WHY[exit]
            return PositionCall(**base, action="exit", headline=f"Sell all {held} shares {when}", exit_reason="average", book_quantity=held,
                                detail=f"On {day:%d %b} it closed at {closes[i]:,.2f}, under its {n}-day average of {average_at(closes, i, n):,.2f}" + (f", {why}." if why else "."))
    last, line = closes[-1], base["average"]
    if last >= line:
        detail = f"Closed at {last:,.2f}, above its {n}-day average of {line:,.2f}."
    elif unread:
        detail = f"Closed under its {n}-day average of {line:,.2f}. The Nifty 50 and its sector are not read for that day yet."
    elif not above:
        detail = f"Under its {n}-day average of {line:,.2f} since the buy. The sell rule starts once it has closed above."
    else:
        detail = f"Under its {n}-day average of {line:,.2f}, {HOLD_WHY[exit]}."
    return PositionCall(**base, action="hold", headline=f"Hold. Stop {stop:,.2f}", detail=detail)


# ---------- the rules in words ----------

def describe(p) -> dict:
    """The base and every rule on top of it, for the Rules tab. The numbers are the ones the code above uses."""
    rule, f = live_rule(), filter_rules()
    sells = {
        "weak50": "Sell at the next open after a close under its 50-day average, but only if it also did worse than both the Nifty 50 and its sector over 20 days.",
        "alone50": "Sell at the next open after a close under its 50-day average, but only while the Nifty 50 is above its own 50-day average.",
        "avg50": "Sell at the next open after a close under its 50-day average.",
    }
    holds = {"weak50": "A stock that only falls along with the market or its sector is held.", "alone50": "While the whole market is weak, it is held.", "avg50": ""}
    return {
        "rule": rule.key,
        "base": {"title": "The base: a strong stock breaks out", "rules": [
            f"It rose more than {strong.LEAD_RS:.0%} of all stocks over the last 3 months.",
            "It closes above its 50-day average.",
            f"It closes above its highest price of the last {strong.HIGH_DAYS} days.",
            f"The day's volume is {strong.LEAD_VOLUME:g}x its usual or more.",
            f"It closes in the top {1 - strong.LEAD_CLOSE:.0%} of the day's range."]},
        "on_top": [
            {"title": "When to buy", "rules": [
                "Only while the Nifty 50 closes above its 50-day average. Under it, no new buys.",
                f"Only stocks at ₹{f.min_price:g} or more that trade ₹{f.min_turnover_cr:g} crore a day, and not under ASM / GSM surveillance.",
                "Buy at the next day's open. That one day only: a missed buy is not chased.",
                f"At most {p.max_new_trades_day} new trades a day, strongest stock first." if p.max_new_trades_day else "Strongest stock first."]},
            {"title": "How much", "rules": [
                f"Lose at most {risk_pct_of(p):g}% of your real Kite account if the stop-loss is hit.",
                f"At most {p.max_position_pct:g}% of the account in one stock, and only with free cash.",
                *([f"Half the risk after {p.halve_after_losses} losses in a row, until a win."] if p.halve_after_losses else []),
                f"No new buys for the rest of the week after losing {p.weekly_limit_r:g}R (1R is the money risked on one trade)."]},
            {"title": "When to sell", "rules": [
                f"Stop-loss {strong.STOP_ATR:g} average day-ranges under the breakout close, {strong.MAX_RISK:.0%} at most. It never moves.",
                " ".join(x for x in (sells[rule.exit], holds[rule.exit]) if x),
                "No target: a rising stock is kept."]},
        ],
    }
