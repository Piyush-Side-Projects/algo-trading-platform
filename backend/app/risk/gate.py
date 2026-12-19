"""Risk gate (video 20): every order passes these checks before it reaches a broker.

It wraps any Broker (today the in-memory demo broker; later a Kite adapter) behind the same interface, so
the risk logic does not change when the real broker is plugged in. A BUY must:

  1. not come after the day / week loss limit in R was hit,
  2. carry a structural stop below the entry (it sets the trade's 1R),
  3. carry a target above the entry (entry, stop and target locked before the order),
  4. risk no more than 1R = risk % of current equity ((entry - stop) x quantity),
  5. need no more than the max position size (delivery: full amount, no leverage).

Sells that reduce or close a position always pass. Each filled sell is recorded in R against the risk at
entry. A position's stop can be raised, never lowered. Whether the stop sits at real structure is checked
when the trade is planned (POST /api/risk/plan), because the order alone does not carry the chart setup.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Callable

from app.broker.base import Broker
from app.core.models import Funds, Order, OrderRequest, OrderStatus, OrderType, Position, Side
from app.data.base import MarketDataProvider
from app.risk.rules import LossLimits, LossStatus, RiskParams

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

    def check(self, req: OrderRequest) -> str | None:
        """The reason a BUY would be refused, or None if it passes."""
        if req.side != Side.BUY:
            return None
        st = self.limits.status(self.clock(), self.params)
        if st.blocked:
            return st.reason
        ref = req.limit_price if req.order_type == OrderType.LIMIT and req.limit_price else self._data.quote(req.symbol).ltp
        if req.stop_price is None:
            return "a structural stop is required (plan it on the Risk tab)"
        if req.stop_price >= ref:
            return f"the stop ({req.stop_price:,.2f}) must be below the entry ({ref:,.2f}) for a buy"
        if req.target_price is None or req.target_price <= ref:
            return "lock a target above the entry before the order"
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
                risk = (o.filled_price - req.stop_price) * req.quantity
                old, old_stop = self._trade.get(req.symbol, (0.0, req.stop_price))
                self._trade[req.symbol] = (old + risk, max(old_stop, req.stop_price) if old else req.stop_price)
                one_r = self.inner.funds().equity * self.params.risk_pct / 100
                o.message += f"; risk ₹{risk:,.0f} = {risk / one_r:.2f}R"
            else:
                p = held.get(req.symbol)
                risk, stop = self._trade.get(req.symbol, (0.0, 0.0))
                if p and risk > 0:
                    part = risk * req.quantity / p.quantity
                    r = (o.filled_price - p.avg_price) * req.quantity / part
                    self.limits.record(self.clock(), r)
                    o.message += f"; result {r:+.2f}R"
                    left = risk - part
                    if left > 1e-9:
                        self._trade[req.symbol] = (left, stop)
                    else:
                        self._trade.pop(req.symbol, None)
            return o

    def set_stop(self, symbol: str, stop: float) -> Position:
        """Move a position's stop, only toward profit (up, for a long). The new stop is the gate's record; a
        live adapter would also modify the stop order at the broker."""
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
