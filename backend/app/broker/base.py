"""Read-only broker account. Trades are placed by hand on Kite; the app only reads what happened.

`BrokerAccount` is the contract the Kite adapter (app/broker/kite.py) implements: orders, fills (trades),
positions, holdings and funds. Nothing here places, modifies or cancels an order.
"""
from abc import ABC, abstractmethod
from datetime import datetime

from pydantic import BaseModel

from app.core.models import Side


class BrokerNotConnected(Exception):
    """Raised by every read while the broker session is not connected (no login today, or adapter not wired)."""


class AccountStatus(BaseModel):
    broker: str
    connected: bool
    message: str
    user: str | None = None
    login_url: str | None = None  # where the daily manual login starts, once the adapter is wired


class BrokerOrder(BaseModel):
    order_id: str
    symbol: str
    exchange: str = "NSE"
    side: Side
    order_type: str  # MARKET | LIMIT | SL | SL-M
    product: str  # CNC (delivery) | MIS | ...
    quantity: int
    filled_quantity: int = 0
    price: float | None = None
    trigger_price: float | None = None
    average_price: float | None = None
    status: str  # COMPLETE | OPEN | CANCELLED | REJECTED | TRIGGER PENDING | ...
    status_message: str | None = None
    placed_at: datetime | None = None


class Fill(BaseModel):
    """One executed trade (a fill) of an order."""
    trade_id: str
    order_id: str
    symbol: str
    exchange: str = "NSE"
    side: Side
    quantity: int
    price: float
    product: str = "CNC"
    filled_at: datetime | None = None


class BrokerPosition(BaseModel):
    symbol: str
    exchange: str = "NSE"
    product: str
    quantity: int
    average_price: float
    last_price: float
    pnl: float


class Holding(BaseModel):
    symbol: str
    exchange: str = "NSE"
    quantity: int  # settled plus T1 shares
    average_price: float
    last_price: float
    pnl: float
    sold_today: int = 0  # shares of it sold today (Kite's used_quantity), still listed until settlement


class AccountFunds(BaseModel):
    cash: float  # available to trade
    used: float
    net: float


def account_value(funds: AccountFunds, holdings: list[Holding], positions: list[BrokerPosition]) -> float:
    """What the account is worth: free cash + shares held (less those sold today, whose money is back in cash) +
    delivery shares bought today, which Kite lists under positions until the next day. Trades are sized from this.
    Cash blocked by an unfilled buy order is left out, so an open order can only make the next trade smaller."""
    shares = sum((h.quantity - h.sold_today) * h.last_price for h in holdings)
    today = sum(p.quantity * p.last_price for p in positions if p.product == "CNC" and p.quantity > 0)
    return round(funds.cash + shares + today, 2)


class BrokerAccount(ABC):
    name: str = ""

    @abstractmethod
    def status(self) -> AccountStatus: ...

    @abstractmethod
    def orders(self) -> list[BrokerOrder]: ...

    @abstractmethod
    def trades(self) -> list[Fill]: ...

    @abstractmethod
    def positions(self) -> list[BrokerPosition]: ...

    @abstractmethod
    def holdings(self) -> list[Holding]: ...

    @abstractmethod
    def funds(self) -> AccountFunds: ...
