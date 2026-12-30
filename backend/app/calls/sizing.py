"""How many shares to buy, for alerts. The same rules as the call panel (frontend TradePanel.tsx: readSetup, useCall):
keep the two in step.

`buy_order` reads the Daily setup: buy now, a limit buy, or not a buy yet. `size_buy` turns a buy into a share count
from the real Kite account: risk % of the account / risk per share, cut by the largest-position rule and free cash.
Without a Kite login there is no count, never an assumed account size.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.analysis.pipeline import AnalysisResult
from app.broker.base import BrokerAccount, BrokerNotConnected, account_value
from app.core.models import Side
from app.risk.gate import RiskGate

MIN_RR = 2.0  # StageParams.min_rr
LOG_IN = "Log in to Kite to see how much to buy."


@dataclass
class KiteBalance:
    equity: float
    cash: float
    held: set[str] = field(default_factory=set)
    ordered: dict[str, float] = field(default_factory=dict)  # money an open buy order holds back, by stock: in `equity`, not in `cash`


def rupees(x: float) -> str:
    """₹1,25,000: whole rupees with Indian digit groups."""
    s = str(round(x))
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"₹{head},{tail}" if head else f"₹{tail}"


def read_balance(account: BrokerAccount) -> KiteBalance | None:
    try:
        funds, holdings, positions, orders = account.funds(), account.holdings(), account.positions(), account.orders()
    except BrokerNotConnected:
        return None
    held = {h.symbol for h in holdings if h.quantity - h.sold_today > 0} | {p.symbol for p in positions if p.quantity > 0}
    ordered: dict[str, float] = {}
    for o in orders:
        if o.side == Side.BUY and o.status == "OPEN" and o.product == "CNC" and o.price:
            ordered[o.symbol] = ordered.get(o.symbol, 0.0) + (o.quantity - o.filled_quantity) * o.price
    return KiteBalance(account_value(funds, holdings, positions) + sum(ordered.values()), max(0.0, funds.cash), held, ordered)


def buy_order(res: AnalysisResult, min_rr: float = MIN_RR) -> dict:
    """{"action": "buy" | "limit" | "wait", "price", "why"}: `why` says what is missing when it is not a buy."""
    s, last = res.seven_stage.current, res.candles[-1].close
    wait = lambda why: {"action": "wait", "price": None, "why": why}
    if s is None or s.direction != "bullish" or s.stop is None:
        return wait("No complete buy setup.")
    if s.passed == 7 and s.entry is not None:
        if s.outcome in ("stopped", "final", "t1_then_be", "t1_open"):
            return wait("Too late to enter this setup.")
        target = s.final if s.final is not None else s.t1
        if last <= s.stop:
            return wait("Price is below the stop.")
        if target is not None and (target - last) / (last - s.stop) < min_rr:
            return wait(f"Price ran up: reward is under {min_rr:g}x the risk.")
        return {"action": "buy", "price": round(last, 2), "why": ""}
    if s.plan_ready and s.limit_entry is not None and s.limit_entry > s.stop:
        return {"action": "limit", "price": round(s.limit_entry, 2), "why": ""}
    return wait(s.blocker or "The setup is not complete.")


def size_buy(g: RiskGate, symbol: str, price: float, stop: float, bal: KiteBalance | None) -> tuple[int | None, str]:
    """(shares, why). None = not known (no Kite login); 0 = don't buy, with the reason."""
    for st in (g.risk_status(), g.guard(), g.tilt()):
        if st.blocked:
            return 0, st.reason
    if g.held(symbol) > 0 or (bal and symbol in bal.held):
        return 0, "You already hold it."
    if bal is None:
        return None, LOG_IN
    if bal.equity <= 0:
        return 0, "No money in the Kite account."
    p, cap = g.params, g.guard().max_risk_pct_now
    pct = min(p.risk_pct, g.model_status()["risk_pct_now"], cap if cap is not None else p.risk_pct) * g.tilt().risk_factor
    by_risk = math.floor(bal.equity * pct / 100 / (price - stop))
    by_cap = math.floor(bal.equity * p.max_position_pct / 100 / price)
    by_cash = math.floor(bal.cash / price)
    if by_cash == 0:
        return 0, "Not enough free cash for one share."
    if by_risk == 0:
        return 0, "One share risks more than your limit per trade."
    if by_cap == 0:
        return 0, "One share is over the largest-position rule."
    return min(by_risk, by_cap, by_cash), ""
