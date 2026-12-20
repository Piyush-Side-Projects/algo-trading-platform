"""Domain models shared by every layer (data, analysis, risk gate, broker account, API)."""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class OrderStatus(str, Enum):
    OPEN = "OPEN"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class Candle(BaseModel):
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


class Quote(BaseModel):
    symbol: str
    ltp: float
    change: float
    change_pct: float
    ts: datetime


class OrderRequest(BaseModel):
    """A trade as the risk gate sees it: one checked before it is made, or a fill booked after it happened on Kite."""
    symbol: str
    side: Side
    quantity: int = Field(gt=0)
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    stop_price: float | None = None  # structural stop for a BUY: sets the trade's 1R and the R of its result
    target_price: float | None = None
    plan_id: str | None = None  # BUY: the plan (from the call) this trade follows
    exit_reason: str | None = None  # SELL: stop | target | zone_close | opposing_choch | news | time_stop


class Order(OrderRequest):
    id: str
    status: OrderStatus
    created_at: datetime
    filled_price: float | None = None
    filled_at: datetime | None = None
    message: str = ""


class Position(BaseModel):
    symbol: str
    quantity: int
    avg_price: float
    ltp: float
    pnl: float
    stop: float | None = None
    risk_amount: float | None = None  # money at risk at entry (1R for this trade)
    open_r: float | None = None  # unrealised result in R


class Funds(BaseModel):
    cash: float
    positions_value: float
    equity: float
    realised_pnl: float


class ParamSpec(BaseModel):
    """One tunable threshold with its default and bounds, as listed by the API."""
    name: str
    type: str  # "int" | "float"
    default: float
    min: float | None = None
    max: float | None = None
    description: str = ""
