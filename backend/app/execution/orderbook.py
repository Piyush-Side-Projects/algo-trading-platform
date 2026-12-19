"""Order book model and slippage walk.

The chart shows the last traded price. What a market order pays depends on the resting orders on the other side
right now: a buy crosses the spread and eats asks level by level until it is filled. Candles alone carry no
depth, so depth is an optional input (`DepthProvider`): `NoDepth` (default, nothing assumed) or, later,
a broker feed such as Kite's 5-level market depth.
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field



class Level(BaseModel):
    price: float = Field(gt=0)
    qty: float = Field(gt=0)


class OrderBook(BaseModel):
    symbol: str
    ts: datetime
    last: float  # last traded price (what the chart shows)
    bids: list[Level]  # best (highest) first
    asks: list[Level]  # best (lowest) first
    source: str = "simulated"

    @property
    def best_bid(self) -> float | None:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> float | None:
        return self.asks[0].price if self.asks else None

    @property
    def spread(self) -> float | None:
        return round(self.best_ask - self.best_bid, 4) if self.bids and self.asks else None

    @property
    def mid(self) -> float | None:
        return (self.best_ask + self.best_bid) / 2 if self.bids and self.asks else None

    @property
    def spread_pct(self) -> float | None:
        return round(self.spread / self.mid * 100, 4) if self.spread is not None and self.mid else None


class FillLevel(BaseModel):
    price: float
    qty: float


class Fill(BaseModel):
    side: str  # "BUY" eats asks, "SELL" eats bids
    quantity: float
    filled: float
    unfilled: float
    avg_price: float | None
    levels: list[FillLevel]
    reference: float  # price the trader had in mind (chart / last price by default)
    slippage: float | None  # per unit vs the reference, positive = worse
    slippage_total: float | None
    slippage_pct: float | None


def walk(book: OrderBook, side: str, qty: float, reference: float | None = None) -> Fill:
    """A market order of `qty` against the book: which levels it takes and the average price."""
    ladder = book.asks if side == "BUY" else book.bids
    ref = reference if reference is not None else book.last
    left, cost, used = qty, 0.0, []
    for lv in ladder:
        if left <= 0:
            break
        take = min(left, lv.qty)
        used.append(FillLevel(price=lv.price, qty=take))
        cost += take * lv.price
        left -= take
    filled = qty - left
    avg = cost / filled if filled else None
    slip = None if avg is None else ((avg - ref) if side == "BUY" else (ref - avg))
    return Fill(side=side, quantity=qty, filled=filled, unfilled=max(0.0, left), avg_price=round(avg, 4) if avg else None,
                levels=used, reference=ref, slippage=round(slip, 4) if slip is not None else None,
                slippage_total=round(slip * filled, 2) if slip is not None else None,
                slippage_pct=round(slip / ref * 100, 4) if slip is not None and ref else None)


class DepthProvider:
    """Where order book depth comes from. Returns None when there is no depth feed."""
    name = "none"

    def depth(self, symbol: str, thin: bool = False) -> OrderBook | None:
        return None


class NoDepth(DepthProvider):
    name = "none"


