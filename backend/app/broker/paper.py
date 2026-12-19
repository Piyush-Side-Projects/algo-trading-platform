"""In-memory paper broker. Fills MARKET orders at the data provider's last price.
LIMIT orders fill immediately if marketable, otherwise stay OPEN. Nothing leaves this process.

Risk (video 20): a BUY may carry its structural stop, which sets the trade's 1R (no stop: 1R = risk % of
equity at the fill). Each sell records its result in R. Once the day or week loss limit in R is hit, new
BUY orders are rejected; sells that close positions still go through. A stop can be raised, never lowered."""
import threading
import uuid
from datetime import datetime, timezone
from typing import Callable

from app.broker.base import Broker
from app.core.models import (Funds, Order, OrderRequest, OrderStatus, OrderType, Position, Side)
from app.data.base import MarketDataProvider
from app.risk.rules import LossLimits, LossStatus, RiskParams


class PaperBroker(Broker):
    is_live = False

    def __init__(self, data: MarketDataProvider, starting_cash: float,
                 clock: Callable[[], datetime] | None = None) -> None:
        self._data = data
        self._starting_cash = starting_cash
        self._lock = threading.Lock()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.risk = RiskParams()
        self.reset()

    def reset(self) -> None:
        self._cash = self._starting_cash
        self._realised = 0.0
        self._orders: dict[str, Order] = {}
        self._pos: dict[str, tuple[int, float]] = {}  # symbol -> (qty, avg_price)
        self._trade_risk: dict[str, tuple[float, float | None]] = {}  # symbol -> (money at risk, stop)
        self.limits = LossLimits()

    def risk_status(self) -> LossStatus:
        return self.limits.status(self.clock(), self.risk)

    def place_order(self, req: OrderRequest) -> Order:
        with self._lock:
            now = self.clock()
            order = Order(**req.model_dump(), id=uuid.uuid4().hex[:12], status=OrderStatus.OPEN, created_at=now)
            ltp = self._data.quote(req.symbol).ltp
            if req.side == Side.BUY:
                st = self.limits.status(now, self.risk)
                if st.blocked:
                    return self._store(order, OrderStatus.REJECTED, st.reason)
                ref = req.limit_price if req.order_type == OrderType.LIMIT and req.limit_price else ltp
                if req.stop_price is not None and req.stop_price >= ref:
                    return self._store(order, OrderStatus.REJECTED, "stop must be below the entry price for a buy")
            if req.order_type == OrderType.LIMIT:
                if req.limit_price is None:
                    return self._store(order, OrderStatus.REJECTED, "limit_price is required for LIMIT orders")
                marketable = ltp <= req.limit_price if req.side == Side.BUY else ltp >= req.limit_price
                if not marketable:
                    return self._store(order, OrderStatus.OPEN, "waiting for price")
            return self._fill(order, ltp, now)

    def _store(self, order: Order, status: OrderStatus, msg: str) -> Order:
        order.status, order.message = status, msg
        self._orders[order.id] = order
        return order

    def _equity(self) -> float:
        return self._cash + sum(self._data.quote(s).ltp * q for s, (q, _) in self._pos.items())

    def _fill(self, order: Order, price: float, now: datetime) -> Order:
        qty, avg = self._pos.get(order.symbol, (0, 0.0))
        note = "paper fill"
        if order.side == Side.BUY:
            cost = price * order.quantity
            if cost > self._cash:
                return self._store(order, OrderStatus.REJECTED, "insufficient funds (delivery: full amount, no leverage)")
            one_r = self._equity() * self.risk.risk_pct / 100
            if order.stop_price is not None:
                risk = (price - order.stop_price) * order.quantity
                note += f"; risk ₹{risk:,.0f} = {risk / one_r:.2f}R"
                if risk > one_r * 1.001:
                    note += f" (above the {self.risk.risk_pct:g}% limit: size down)"
            else:
                risk = one_r
                note += f"; no stop given, 1R taken as {self.risk.risk_pct:g}% of equity (₹{one_r:,.0f})"
            old_risk, old_stop = self._trade_risk.get(order.symbol, (0.0, None))
            self._trade_risk[order.symbol] = (old_risk + risk, order.stop_price if order.stop_price is not None else old_stop)
            self._cash -= cost
            new_qty = qty + order.quantity
            self._pos[order.symbol] = (new_qty, (avg * qty + cost) / new_qty)
        else:
            if order.quantity > qty:  # long-only for now; shorting is a later design decision
                return self._store(order, OrderStatus.REJECTED, "cannot sell more than held")
            pnl = (price - avg) * order.quantity
            risk, stop = self._trade_risk.get(order.symbol, (0.0, None))
            part = risk * order.quantity / qty
            if part > 0:
                r = pnl / part
                self.limits.record(now, r)
                note += f"; result {r:+.2f}R"
            self._cash += price * order.quantity
            self._realised += pnl
            left = qty - order.quantity
            if left:
                self._pos[order.symbol] = (left, avg)
                self._trade_risk[order.symbol] = (risk - part, stop)
            else:
                self._pos.pop(order.symbol, None)
                self._trade_risk.pop(order.symbol, None)
        order.filled_price, order.filled_at = round(price, 2), now
        return self._store(order, OrderStatus.FILLED, note)

    def set_stop(self, symbol: str, stop: float) -> Position:
        """Move a position's stop. Only toward profit (up, for a long): never widened."""
        with self._lock:
            if symbol not in self._pos:
                raise KeyError(symbol)
            risk, cur = self._trade_risk.get(symbol, (0.0, None))
            if cur is not None and stop < cur:
                raise ValueError(f"stop can move toward profit, never away ({cur:,.2f} → {stop:,.2f} widens it)")
            if stop >= self._data.quote(symbol).ltp:
                raise ValueError("stop must stay below the current price")
            self._trade_risk[symbol] = (risk, stop)
        return next(p for p in self.positions() if p.symbol == symbol)

    def cancel_order(self, order_id: str) -> Order:
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise KeyError(order_id)
            if order.status == OrderStatus.OPEN:
                order.status, order.message = OrderStatus.CANCELLED, "cancelled by user"
            return order

    def orders(self) -> list[Order]:
        return sorted(self._orders.values(), key=lambda o: o.created_at, reverse=True)

    def positions(self) -> list[Position]:
        out = []
        for sym, (qty, avg) in self._pos.items():
            ltp = self._data.quote(sym).ltp
            risk, stop = self._trade_risk.get(sym, (0.0, None))
            pnl = (ltp - avg) * qty
            out.append(Position(symbol=sym, quantity=qty, avg_price=round(avg, 2), ltp=ltp, pnl=round(pnl, 2),
                                stop=stop, risk_amount=round(risk, 2) if risk else None,
                                open_r=round(pnl / risk, 2) if risk else None))
        return out

    def funds(self) -> Funds:
        pv = sum(p.ltp * p.quantity for p in self.positions())
        return Funds(cash=round(self._cash, 2), positions_value=round(pv, 2),
                     equity=round(self._cash + pv, 2), realised_pnl=round(self._realised, 2))
