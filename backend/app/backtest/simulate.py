"""Replay the stored calls (signals.py) with money: a starting amount, one shared account, whole shares, real charges.

Each evening, after the close:
- the day's calls become orders for the next session only: a limit buy at the call's price, or a buy at the open.
  The best reward for its risk goes first. Size = risk % of the account / risk per share, cut by the largest position
  and by free cash (limit orders block cash, as on Kite). A setup is bought once.
- structure moves the open trades: after T1, a bullish BOS trails the stop below the newest higher low; a bearish CHoCH
  sells at the next open.

In the session (Daily candles, so when one candle touches both the stop and a target, the stop is taken first):
- a limit buy fills at its price, or at the open when that is lower. No buy when the open is already at or below the stop.
  A buy at the open is skipped if the price ran so far that the reward is under 2x the risk.
- the stop sells everything at the stop, or at the open when price gaps below it. T1 sells half and moves the stop to
  the buy price from the next candle. The final target sells the rest.
- on the day a limit buy fills during the session only the stop is checked: a Daily candle can't show if the high came
  before the fill.

Other ways to sell (rules.EXITS) replace the second evening step and both targets.

Account rules as in the app: new trades a day, weekly loss limit in R, half risk after losses in a row.
`slippage_pct` makes every buy at the open and every sale at a stop or at the open that much worse; limit buys and targets
get their price. A buy that free cash cuts to less than half its size is skipped: charges would eat it.

Not modelled: income tax, dividends, and rules that need your input (feelings, notes, cooling-off minutes).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

from app.backtest.charges import Charges, buy_charges, sell_charges
from app.backtest.exits import AVERAGE, IN_A_ROW, LAGS, average_exit, is_under
from app.backtest.strong import MOM_KEEP
from app.calls.sizing import MIN_RR
from app.risk.rules import RiskParams, risk_pct_of

PARTIAL = 0.5
TRAIL_BUFFER_PCT = 0.05  # ManagementRules.trail_buffer_pct
TARGET_R, TRAIL_ATR = 3, 3  # the ways to sell "three" and "atr3"


@dataclass(frozen=True)
class Care:
    """Ways to make the ride calmer (calm.py). None or 0 = not used. R = what the trade risked, from its buy price to its first stop."""
    book_r: float = 0  # at this profit sell `book_part` and move the stop to the buy price from the next candle
    book_part: float = 0.5
    even_r: float = 0  # at this profit only move the stop to the buy price
    slow: int = 0  # sell a trade that is under its buy price after this many sessions
    week_buys: int = 0  # new buys in any 5 sessions
    unproven: int = 0  # open trades that aren't 1R in profit yet, at most
    pause: int = 0  # no new buys while this many trades were closed at a loss in the last 10 sessions
    month_pct: float = 0  # no new buys for the rest of a month in which the account is down this much
    most_open: int = 0


@dataclass
class Order:
    symbol: str
    action: str
    price: float
    stop: float
    t1: float | None
    final: float
    setup: str
    shares: int
    risk_money: float  # what one trade may lose, for re-sizing at the open


@dataclass
class Trade:
    symbol: str
    opened: str
    entry: float
    stop0: float
    t1: float | None
    final: float
    shares: int
    risk: float
    stop: float = 0.0
    left: int = 0
    t1_hit: bool = False
    exit_next_open: bool = False
    half: str = ""  # selling half early: "" not yet, "next" at the next open, "done"
    weeks: int = 0  # weekly closes in a row under the 40-week average
    why: str = ""  # of a ranking: why it is sold
    above: bool = False  # closed above the average it is sold under
    proceeds: float = 0.0
    charges: Charges = field(default_factory=Charges)
    last_sell_day: str = ""
    exits: list[dict] = field(default_factory=list)
    closed: str | None = None
    reason: str | None = None

    def gross(self, mark: float) -> float:
        return self.proceeds + self.left * mark - self.shares * self.entry


@dataclass
class Result:
    start: float
    curve: list[tuple[str, float]]
    trades: list[Trade]
    marks: dict[str, float]  # last close of the stocks still held
    charges: Charges
    calls: int  # setups that gave a buy call
    unfilled: int  # price never came to the order, or it ran away
    no_money: int  # not enough cash, or one share was over a size rule
    blocked: int  # stopped by an account rule (trades a day, weekly loss limit)
    exposure_pct: float  # average share of the account in stocks
    flows: dict[str, float] = field(default_factory=dict)  # extra money paid in (+) or out (-) after the close
    traded: dict[str, float] = field(default_factory=dict)  # per day: sales (+) and buys (-), charges taken out


def fit(cash: float, price: float) -> int:
    """Whole shares `cash` pays for with the buy charges on top."""
    if price <= 0 or cash <= 0:
        return 0
    return max(0, math.floor(cash / (price + buy_charges(price).total) + 1e-9))


def shares_for(equity: float, free: float, risk_money: float, max_position_pct: float, price: float, stop: float) -> tuple[int, int]:
    """(whole shares the rules ask for, how many of them the free cash pays for). Live calls use it too."""
    full = min(math.floor(risk_money / (price - stop)), math.floor(equity * max_position_pct / 100 / price))
    return full, min(full, fit(free, price))


def highest_buy(stop: float, final: float, min_rr: float) -> float:
    """Above this price the reward is under min_rr x the risk, so a buy at the open is skipped."""
    return (final + min_rr * stop) / (1 + min_rr)


def simulate(stocks: list[dict], days: list[str], amount: float, p: RiskParams | None = None,
             min_rr: float = MIN_RR, exit: str = "today", slippage_pct: float = 0.0,
             slots: int | None = None, extra: tuple[float, dict[str, bool]] | None = None,
             scale: tuple[dict[str, float], dict[str, float], set[str]] | None = None, care: Care | None = None) -> Result:
    """`stocks`: entries from signals.py. `days`: the sessions to trade, oldest first; calls from the evening before the
    first one are used too, if stored. `min_rr`, `exit`, `slots`: see rules.py. With
    `slots` the account rules (new trades a day, weekly limit, half risk) don't apply: every part is bought at once.
    `extra`: (money, {evening: put it in / take it out}). It is taken out of free cash only, so it can take a while to be back;
    `Result.flows` has every payment, so that it is never read as profit.
    `scale`: (evening -> share of the usual risk, evening -> share of the usual largest position, evenings after which everything
    is sold at the next open), see regimes.py. `care`: see Care."""
    p = p or RiskParams()
    risk_pct = risk_pct_of(p)
    by = {s["symbol"]: s for s in stocks}
    at = {sym: {d: i for i, d in enumerate(s["days"])} for sym, s in by.items() if s["signals"]}
    calls_on: dict[str, list[tuple[str, list]]] = {}
    for sym, s in by.items():
        for d, sig in s["signals"].items():
            calls_on.setdefault(d, []).append((sym, sig))

    worse = slippage_pct / 100
    cash = amount
    total = Charges()
    held: dict[str, Trade] = {}
    trades: list[Trade] = []
    orders: list[Order] = []
    curve: list[tuple[str, float]] = []
    state: dict[tuple[str, str], str] = {}  # setup -> the best thing that happened to its call
    week_r: dict[tuple[int, int], float] = {}
    streak, exposure = 0, 0.0
    marks: dict[str, float] = {}
    flows: dict[str, float] = {}
    traded: dict[str, float] = {}
    added = 0.0  # extra money still in the account
    today = 0  # sessions so far
    bought: list[int] = []  # the session of every buy
    lost: list[int] = []  # the session of every trade closed at a loss
    since: dict[str, int] = {}  # the session a held stock was bought in
    month, month_start = "", amount

    def note(key: tuple[str, str], what: str) -> None:
        if state.get(key) != "filled":
            state[key] = what

    def week(d: str) -> tuple[int, int]:
        return date.fromisoformat(d).isocalendar()[:2]

    def sell(t: Trade, d: str, n: int, price: float, reason: str) -> None:
        nonlocal cash, total, streak
        ch = sell_charges(n * price, first_sale_today=t.last_sell_day != d)
        t.last_sell_day = d
        t.charges, total = t.charges + ch, total + ch
        cash += n * price - ch.total
        traded[d] = traded.get(d, 0.0) + n * price - ch.total
        t.proceeds += n * price
        t.left -= n
        t.exits.append({"date": d, "shares": n, "price": round(price, 2), "reason": reason})
        week_r[week(d)] = week_r.get(week(d), 0.0) + (price - t.entry) * n / t.risk
        if t.left == 0:
            t.closed, t.reason = d, reason
            streak = streak + 1 if t.gross(0) - t.charges.total < 0 else 0
            if streak:
                lost.append(today)
            held.pop(t.symbol)

    def session(t: Trade, d: str, bar: tuple[float, float, float, float], stop_only: bool = False) -> None:
        o, h, lo, _ = bar
        if lo <= t.stop:
            why = "stop" if t.stop == t.stop0 else "breakeven" if t.stop <= t.entry and t.t1_hit else "trail"
            sell(t, d, t.left, min(t.stop, o) * (1 - worse), why)
            return
        if stop_only:
            return
        if t.t1 is not None and not t.t1_hit and h >= t.t1:
            t.t1_hit = True
            n = math.floor(t.shares * PARTIAL)
            if n > 0:
                sell(t, d, n, max(t.t1, o), "t1")
            t.stop = max(t.stop, t.entry)
        if h >= t.final:
            sell(t, d, t.left, max(t.final, o), "target")
            return
        if care and not t.t1_hit:
            goal = t.entry + (care.book_r or care.even_r or math.inf) * (t.entry - t.stop0)
            if h >= goal:
                t.t1_hit = True
                t.stop = max(t.stop, t.entry)
                if care.book_r and (n := math.floor(t.shares * care.book_part)):
                    sell(t, d, n, max(goal, o), "booked")

    def room_for() -> float:
        """How many new buys `care` allows on this evening."""
        if care.month_pct and equity() <= month_start * (1 - care.month_pct / 100) or care.pause and sum(x > today - 10 for x in lost) >= care.pause:
            return 0
        new = sum(marks[t.symbol] < 2 * t.entry - t.stop0 and not t.t1_hit for t in held.values())
        limits = [(care.week_buys, sum(x > today - 4 for x in bought)), (care.unproven, new), (care.most_open, len(held))]
        return max(0, min((most - have for most, have in limits if most), default=math.inf))

    def follow(t: Trade, d: str) -> None:
        """The evening of an open trade under one of the other ways to sell."""
        s, i = by[t.symbol], at[t.symbol][d]
        if exit in AVERAGE:
            t.exit_next_open, t.above = average_exit(exit, s["c"], i, t.opened == d, t.above, s["against"][i] if "against" in s else 0)
        elif slots:
            place = s["rank"].get(d)  # only on the evenings of a ranking
            t.exit_next_open, t.why = place is not None and not 0 < place <= MOM_KEEP, "cash" if place == -1 else "rank"
            if exit == "weak" and not t.exit_next_open and is_under(s["c"], i, 50) and s["against"][i] & LAGS == LAGS:
                t.exit_next_open, t.why = True, "weak"
        elif exit in ("week40", "half50"):
            week = s["weeks"].get(d)
            if week is not None:
                t.weeks = t.weeks + 1 if week else 0
            t.exit_next_open = t.weeks >= IN_A_ROW
            early, t.above = average_exit("avg50", s["c"], i, t.opened == d, t.above, 0)
            if exit == "half50" and early and not t.half:
                t.half = "next"
        elif exit == "atr3":
            a = max(0, i - 13)
            ranges = [max(s["h"][j], s["c"][j - 1]) - min(s["l"][j], s["c"][j - 1]) if j else s["h"][j] - s["l"][j] for j in range(a, i + 1)]
            top = max(s["h"][at[t.symbol][t.opened]:i + 1])
            t.stop = max(t.stop, round(top - TRAIL_ATR * sum(ranges) / len(ranges), 2))

    def bar_of(sym: str, d: str) -> tuple[float, float, float, float] | None:
        i = at[sym].get(d)
        s = by[sym]
        return None if i is None else (s["o"][i], s["h"][i], s["l"][i], s["c"][i])

    def equity() -> float:
        return cash + sum(t.left * marks[t.symbol] for t in held.values())

    def place(d: str) -> list[Order]:
        """Orders for the next session from the evening of `d`."""
        eq, free = equity(), cash
        if slots:  # what is sold at the next open pays for the new buys
            leaving = [t for t in held.values() if t.exit_next_open]
            free += 0.99 * sum(t.left * marks[t.symbol] for t in leaving)
            room = slots - len(held) + len(leaving)
        allowed = room_for() if care else math.inf
        factor = 0.5 if p.halve_after_losses and streak >= p.halve_after_losses else 1.0
        out = []
        ranked = sorted(calls_on.get(d, []), key=lambda x: (-(x[1][6] if len(x[1]) > 6 else (x[1][4] - x[1][1]) / (x[1][1] - x[1][2])), x[0]))
        for sym, (action, price, stop, t1, final, setup, *_) in ranked:
            key = (sym, setup)
            if sym in held or state.get(key) == "filled":
                continue
            if slots and len(out) >= room or len(out) >= allowed:
                break
            note(key, "unfilled")
            if slots:
                full = math.floor(eq / slots / price)
                risk_money = full * (price - stop) * 1.05  # a slightly higher open doesn't cost a share
                n = min(full, fit(free, price))
            else:
                risk, size = (scale[0].get(d, 1.0), scale[1].get(d, 1.0)) if scale else (1.0, 1.0)
                risk_money = eq * risk_pct / 100 * factor * risk
                full, n = shares_for(eq, free, risk_money, p.max_position_pct * size, price, stop)
            if n <= 0 or n * 2 < full:
                note(key, "no_money")
                continue
            free -= n * price + buy_charges(n * price).total
            out.append(Order(sym, action, price, stop, t1, final, setup, n, risk_money))
        return out

    before = max((d for d in calls_on if days and d < days[0]), default=None)
    prior = max((d for s in stocks for d in s["days"][-300:] if days and d < days[0]), default=None)
    if before is not None and before == prior:
        orders = place(before)

    want = False
    for d in days:
        today += 1
        if d[:7] != month:
            month, month_start = d[:7], equity()
        # sales first, then the day's buys
        for t in list(held.values()):
            b = bar_of(t.symbol, d)
            if b is None:
                continue
            if t.exit_next_open:
                sell(t, d, t.left, b[0] * (1 - worse), t.why or ("choch" if exit == "today" else "average"))
            else:
                if t.half == "next":
                    t.half = "done"
                    if n := math.floor(t.left * PARTIAL):
                        sell(t, d, n, b[0] * (1 - worse), "half")
                session(t, d, b)
        opened = 0
        for od in orders:
            b = bar_of(od.symbol, d)
            key = (od.symbol, od.setup)
            if b is None or b[0] <= od.stop:
                continue
            o, _, lo, _ = b
            at_open = od.action == "buy" or o <= od.price
            if not at_open and lo > od.price:
                continue
            price = o if at_open else od.price
            if od.action == "buy":
                price = o * (1 + worse)
            if od.action == "buy" and (od.final - price) / (price - od.stop) < min_rr:
                continue
            if not slots and (p.max_new_trades_day and opened >= p.max_new_trades_day) or not slots and week_r.get(week(d), 0.0) <= -p.weekly_limit_r:
                note(key, "blocked")
                continue
            # a buy at the open is sized on the open; a limit order keeps the count it was placed with
            n = od.shares if od.action == "limit" else min(od.shares, math.floor(od.risk_money / (price - od.stop)))
            full, n = n, min(n, fit(cash, price))
            if n <= 0 or n * 2 < full:
                note(key, "no_money")
                continue
            ch = buy_charges(n * price)
            cash -= n * price + ch.total
            traded[d] = traded.get(d, 0.0) - n * price - ch.total
            total = total + ch
            t1, final = od.t1 if od.t1 and od.t1 > price else None, od.final
            if exit != "today":
                t1, final = None, {"three": price + TARGET_R * (price - od.stop), "goal": od.final}.get(exit, math.inf)
            t = Trade(od.symbol, d, price, od.stop, t1, final, n, (price - od.stop) * n,
                      stop=od.stop, left=n, charges=ch)
            held[od.symbol] = t
            trades.append(t)
            state[key] = "filled"
            opened += 1
            bought.append(today)
            since[od.symbol] = today
            session(t, d, b, stop_only=not at_open)
        # the evening
        for t in held.values():
            b = bar_of(t.symbol, d)
            if b is None:
                continue
            marks[t.symbol] = b[3]
            if scale and d in scale[2]:
                t.exit_next_open, t.why = True, "cash"
                continue
            if exit != "today":
                follow(t, d)
                if care and care.slow and today - since[t.symbol] >= care.slow and b[3] < t.entry and not t.t1_hit and not t.exit_next_open:
                    t.exit_next_open, t.why = True, "slow"
                continue
            ev = by[t.symbol]["events"].get(d)
            if not ev or t.opened == d:  # the plan is managed from the candle after the entry (calls/manage.py)
                continue
            if ev[0] == "choch":
                t.exit_next_open = True
            elif t.t1_hit and ev[2] > t.opened:
                t.stop = max(t.stop, round(ev[1] * (1 - TRAIL_BUFFER_PCT / 100), 2))
        eq = equity()
        curve.append((d, round(eq, 2)))
        if extra:
            want = extra[1].get(d, want)
            pay = extra[0] - added if want else -min(cash, added)
            if pay:
                cash, added, flows[d] = cash + pay, added + pay, pay
        exposure += (eq - cash) / eq if eq > 0 else 0.0
        orders = place(d)

    # a call given on the last evening has no session to fill in yet
    waiting = {(o.symbol, o.setup) for o in orders}
    outcomes = [v for k, v in state.items() if not (k in waiting and v == "unfilled")]
    return Result(start=amount, curve=curve, trades=trades, marks={t.symbol: marks[t.symbol] for t in held.values()}, charges=total,
                  calls=len(outcomes), unfilled=outcomes.count("unfilled"), no_money=outcomes.count("no_money"),
                  blocked=outcomes.count("blocked"), exposure_pct=round(exposure / len(days) * 100, 1) if days else 0.0, flows=flows, traded=traded)
