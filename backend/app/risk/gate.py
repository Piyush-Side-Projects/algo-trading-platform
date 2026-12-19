"""Risk gate (video 20): every order passes these checks before it reaches a broker.

It wraps any Broker (today the in-memory demo broker; later a Kite adapter) behind the same interface, so
the risk logic does not change when the real broker is plugged in. A BUY must:

  1. not come after the day / week loss limit in R was hit,
  2. execute a written trade plan (video 21): entry, structural stop, targets and management rules written
     before the order, locked once it fills (stop and target come from the plan),
  4. risk no more than 1R = risk % of current equity ((entry - stop) x quantity),
  5. need no more than the max position size (delivery: full amount, no leverage).

Sells that reduce or close a position always pass; an exit that is not one of the pre-written reasons is
flagged. Each filled sell is recorded in R against the risk at entry, and a fully closed plan goes into the
journal. A plan's stop can be raised, never lowered; its targets cannot move once it is open. Whether the stop sits at real structure is checked
when the trade is planned (POST /api/risk/plan), because the order alone does not carry the chart setup.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Callable

from app.broker.base import Broker
from app.core.models import Funds, Order, OrderRequest, OrderStatus, OrderType, Position, Side
from app.data.base import MarketDataProvider
from app.risk.management import Amendment, AmendResult, TradePlan, amend_plan, exit_check
from app.risk.rules import LossLimits, LossStatus, RiskParams
from pydantic import BaseModel


class JournalEntry(BaseModel):
    plan_id: str
    symbol: str
    style: str
    opened_at: datetime
    closed_at: datetime
    result_r: float
    exit_reason: str
    warnings: list[str] = []


def style_of(plan: TradePlan) -> str:
    base = {"leave": "Leave it alone", "breakeven_after_bos": "Breakeven after BOS", "trail_structure": "Trail below higher lows"}[plan.rules.stop_mode]
    return base + (f", {plan.targets[0].close_pct:g}% partial" if len(plan.targets) > 1 else "")

RISK_TOLERANCE = 1.005  # rounding slack on the 1R check


class RiskGate(Broker):
    def __init__(self, inner: Broker, data: MarketDataProvider, params: RiskParams | None = None,
                 clock: Callable[[], datetime] | None = None) -> None:
        self.inner = inner
        self._data = data
        self.params = params or RiskParams()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self.limits = LossLimits()
        self._trade: dict[str, tuple[float, float]] = {}  # symbol -> (money at risk now, stop)
        self._rejected: list[Order] = []
        self.plans: dict[str, TradePlan] = {}
        self.journal: list[JournalEntry] = []
        self._open: dict[str, tuple] = {}  # symbol -> (plan id, opened, banked pnl, warnings, risk at entry)

    @property
    def is_live(self) -> bool:  # type: ignore[override]
        return self.inner.is_live

    def risk_status(self) -> LossStatus:
        return self.limits.status(self.clock(), self.params)

    def _reject(self, req: OrderRequest, reason: str) -> Order:
        o = Order(**req.model_dump(), id=f"gate-{len(self._rejected) + 1}", status=OrderStatus.REJECTED,
                  created_at=self.clock(), message=f"risk gate: {reason}")
        self._rejected.append(o)
        return o

    # ---- written plans (video 21) ----
    def create_plan(self, plan: TradePlan) -> TradePlan:
        with self._lock:
            pid = f"plan-{len(self.plans) + 1}"
            p = plan.model_copy(update={"id": pid, "symbol": plan.symbol.upper(), "status": "planned", "locked": False,
                                        "created_at": self.clock()})
            self.plans[pid] = p
            return p

    def amend(self, plan_id: str, a: Amendment) -> AmendResult:
        with self._lock:
            plan = self.plans[plan_id]
            px = self._data.quote(plan.symbol).ltp if plan.status == "open" else None
            res = amend_plan(plan, a, px)
            if res.accepted:
                self.plans[plan_id] = res.plan
                if plan.status == "open" and plan.symbol in self._trade:
                    risk, _ = self._trade[plan.symbol]
                    self._trade[plan.symbol] = (risk, res.plan.stop)
            return res

    def check(self, req: OrderRequest) -> str | None:
        """The reason a BUY would be refused, or None if it passes. Fills stop/target from the plan."""
        if req.side != Side.BUY:
            return None
        st = self.limits.status(self.clock(), self.params)
        if st.blocked:
            return st.reason
        ref = req.limit_price if req.order_type == OrderType.LIMIT and req.limit_price else self._data.quote(req.symbol).ltp
        plan = self.plans.get(req.plan_id or "")
        if plan is None:
            return "write the trade plan first (entry, stop, targets, management rules) and send its plan_id"
        if plan.status != "planned" or plan.symbol != req.symbol or plan.direction != "bullish":
            return f"{plan.id} is {plan.status}, for {plan.symbol} {plan.direction}: it cannot open this buy"
        if req.symbol in self._open:
            return f"a plan is already open in {req.symbol}: manage that one"
        req.stop_price, req.target_price = plan.stop, plan.targets[0].price
        if req.stop_price is None:
            return "a structural stop is required (plan it on the Risk tab)"
        if req.stop_price >= ref:
            return f"the stop ({req.stop_price:,.2f}) must be below the entry ({ref:,.2f}) for a buy"
        if req.target_price is None or req.target_price <= ref:
            return "lock a target above the entry before the order"
        if self.params.location_rule and plan.range_low and plan.range_high:
            lo, hi = plan.range_low, plan.range_high
            eq = lo + (hi - lo) * self.params.equilibrium_pct / 100
            if ref > eq:
                return (f"price {ref:,.2f} is in premium ({(ref - lo) / (hi - lo) * 100:.0f}% of the range {lo:,.2f}–{hi:,.2f}): "
                        f"in an uptrend buy only in discount, below {eq:,.2f}. Wait for the pullback")
        equity = self.inner.funds().equity
        one_r = equity * self.params.risk_pct / 100
        risk = (ref - req.stop_price) * req.quantity
        if risk > one_r * RISK_TOLERANCE:
            ok = int(one_r // (ref - req.stop_price))
            return (f"risks ₹{risk:,.0f} = {risk / one_r:.2f}R, above 1R (₹{one_r:,.0f} = {self.params.risk_pct:g}% of equity); "
                    f"size {ok:,} shares or fewer")
        cap = equity * self.params.max_position_pct / 100
        if ref * req.quantity > cap:
            return f"needs ₹{ref * req.quantity:,.0f}, above the max position size (₹{cap:,.0f}, {self.params.max_position_pct:g}% of equity)"
        return None

    def place_order(self, req: OrderRequest) -> Order:
        with self._lock:
            reason = self.check(req)
            if reason:
                return self._reject(req, reason)
            held = {p.symbol: p for p in self.inner.positions()}
            o = self.inner.place_order(req)
            if o.status != OrderStatus.FILLED or o.filled_price is None:
                return o
            if req.side == Side.BUY:
                plan = self.plans[req.plan_id]
                self.plans[plan.id] = plan.model_copy(update={"status": "open", "locked": True})
                self._open[req.symbol] = (plan.id, self.clock(), 0.0, [], (o.filled_price - req.stop_price) * req.quantity)
                risk = (o.filled_price - req.stop_price) * req.quantity
                old, old_stop = self._trade.get(req.symbol, (0.0, req.stop_price))
                self._trade[req.symbol] = (old + risk, max(old_stop, req.stop_price) if old else req.stop_price)
                one_r = self.inner.funds().equity * self.params.risk_pct / 100
                o.message += f"; risk ₹{risk:,.0f} = {risk / one_r:.2f}R"
            else:
                p = held.get(req.symbol)
                risk, stop = self._trade.get(req.symbol, (0.0, 0.0))
                if p and risk > 0:
                    pnl = (o.filled_price - p.avg_price) * req.quantity
                    pid, opened, banked, ws, r0 = self._open.get(req.symbol, ("", self.clock(), 0.0, [], risk))
                    r = pnl / r0  # in R of the whole position, so partial exits add up correctly
                    self.limits.record(self.clock(), r)
                    o.message += f"; result {r:+.2f}R"
                    warn = exit_check(self.plans[pid], req.exit_reason, pnl) if pid else []
                    if warn:
                        o.message += "; " + " ".join(warn)
                    left = risk - risk * req.quantity / p.quantity
                    if pid:
                        self._open[req.symbol] = (pid, opened, banked + pnl, ws + warn, r0)
                    if left > 1e-9:
                        self._trade[req.symbol] = (left, stop)
                    else:
                        self._trade.pop(req.symbol, None)
                        if pid:
                            self._open.pop(req.symbol)
                            self.plans[pid] = self.plans[pid].model_copy(update={"status": "closed"})
                            self.journal.append(JournalEntry(plan_id=pid, symbol=req.symbol, style=style_of(self.plans[pid]),
                                                             opened_at=opened, closed_at=self.clock(), result_r=round((banked + pnl) / r0, 3),
                                                             exit_reason=req.exit_reason or "unspecified", warnings=ws + warn))
            return o

    def set_stop(self, symbol: str, stop: float) -> Position:
        """Move a position's stop, only toward profit (up, for a long). The new stop is the gate's record (and the
        plan's); a live adapter would also modify the stop order at the broker."""
        if symbol in self._open:
            res = self.amend(self._open[symbol][0], Amendment(stop=stop))
            if not res.accepted:
                raise ValueError(" ".join(res.errors))
            return next(p for p in self.positions() if p.symbol == symbol)
        with self._lock:
            if symbol not in {p.symbol for p in self.inner.positions()}:
                raise KeyError(symbol)
            risk, cur = self._trade.get(symbol, (0.0, 0.0))
            if cur and stop < cur:
                raise ValueError(f"a stop moves toward profit, never away ({cur:,.2f} → {stop:,.2f} widens it)")
            if stop >= self._data.quote(symbol).ltp:
                raise ValueError("the stop must stay below the current price")
            self._trade[symbol] = (risk, stop)
        return next(p for p in self.positions() if p.symbol == symbol)

    # ---- pass-through, with risk fields added ----
    def cancel_order(self, order_id: str) -> Order:
        return self.inner.cancel_order(order_id)

    def orders(self) -> list[Order]:
        return sorted(self.inner.orders() + self._rejected, key=lambda o: o.created_at, reverse=True)

    def positions(self) -> list[Position]:
        out = []
        for p in self.inner.positions():
            risk, stop = self._trade.get(p.symbol, (0.0, None))
            out.append(p.model_copy(update={"stop": stop, "risk_amount": round(risk, 2) if risk else None,
                                            "open_r": round(p.pnl / risk, 2) if risk else None}))
        return out

    def funds(self) -> Funds:
        return self.inner.funds()

    def reset(self) -> None:
        self.inner.reset()
        self.limits = LossLimits()
        self._trade.clear()
        self._rejected.clear()
        self.plans.clear()
        self.journal.clear()
        self._open.clear()
