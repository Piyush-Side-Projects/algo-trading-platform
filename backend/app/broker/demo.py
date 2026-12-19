"""In-memory demo broker: the test and demo implementation of the Broker interface until the Kite adapter
is wired. Fills MARKET orders at the data provider's last price; LIMIT orders fill immediately if marketable,
otherwise stay OPEN. Nothing leaves this process. Risk rules live in app/risk/gate.py, not here."""
import threading
import uuid
from datetime import datetime, timezone

from app.broker.base import Broker
from app.core.models import (Funds, Order, OrderRequest, OrderStatus, OrderType, Position, Side)
from app.data.base import MarketDataProvider


class DemoBroker(Broker):
    is_live = False

    def __init__(self, data: MarketDataProvider, starting_cash: float) -> None:
        self._data = data
        self._starting_cash = starting_cash
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self._cash = self._starting_cash
        self._realised = 0.0
        self._orders: dict[str, Order] = {}
        self._pos: dict[str, tuple[int, float]] = {}  # symbol -> (qty, avg_price)

    def place_order(self, req: OrderRequest) -> Order:
        with self._lock:
            now = datetime.now(timezone.utc)
            order = Order(**req.model_dump(), id=uuid.uuid4().hex[:12], status=OrderStatus.OPEN, created_at=now)
            ltp = self._data.quote(req.symbol).ltp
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

    def _fill(self, order: Order, price: float, now: datetime) -> Order:
        qty, avg = self._pos.get(order.symbol, (0, 0.0))
        if order.side == Side.BUY:
            cost = price * order.quantity
            if cost > self._cash:
                return self._store(order, OrderStatus.REJECTED, "insufficient funds (delivery: full amount, no leverage)")
            self._cash -= cost
            new_qty = qty + order.quantity
            self._pos[order.symbol] = (new_qty, (avg * qty + cost) / new_qty)
        else:
            if order.quantity > qty:  # long-only for now; shorting is a later design decision
                return self._store(order, OrderStatus.REJECTED, "cannot sell more than held")
            self._cash += price * order.quantity
            self._realised += (price - avg) * order.quantity
            left = qty - order.quantity
            if left:
                self._pos[order.symbol] = (left, avg)
            else:
                self._pos.pop(order.symbol, None)
        order.filled_price, order.filled_at = round(price, 2), now
        return self._store(order, OrderStatus.FILLED, "demo fill")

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
            out.append(Position(symbol=sym, quantity=qty, avg_price=round(avg, 2), ltp=ltp, pnl=round((ltp - avg) * qty, 2)))
        return out

    def funds(self) -> Funds:
        pv = sum(p.ltp * p.quantity for p in self.positions())
        return Funds(cash=round(self._cash, 2), positions_value=round(pv, 2),
                     equity=round(self._cash + pv, 2), realised_pnl=round(self._realised, 2))
