from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api import deps
from app.backtest.engine import BacktestResult, run_backtest
from app.broker import Broker
from app.config import settings
from app.core.models import Candle, Funds, Order, OrderRequest, Position, Quote
from app.data import MarketDataProvider
from app.strategies import REGISTRY, ParamSpec, get_strategy

router = APIRouter(prefix="/api")


@router.get("/health")
def health(b: Broker = Depends(deps.broker)) -> dict[str, Any]:
    return {"status": "ok", "data_provider": settings.data_provider, "broker": settings.broker,
            "live_trading": b.is_live, "currency": settings.currency}


@router.get("/watchlist", response_model=list[Quote])
def watchlist(d: MarketDataProvider = Depends(deps.data_provider)):
    return [d.quote(s) for s in settings.watchlist]


@router.get("/history/{symbol}", response_model=list[Candle])
def history(symbol: str, interval: str = "1d", bars: int = 250,
            d: MarketDataProvider = Depends(deps.data_provider)):
    try:
        return d.history(symbol.upper(), interval, min(max(bars, 10), 2000))
    except ValueError as e:
        raise HTTPException(400, str(e))


class StrategyInfo(BaseModel):
    name: str
    description: str
    params: list[ParamSpec]


@router.get("/strategies", response_model=list[StrategyInfo])
def strategies():
    return [StrategyInfo(name=c.name, description=c.description, params=c.params) for c in REGISTRY.values()]


class BacktestRequest(BaseModel):
    symbol: str
    strategy: str
    params: dict[str, float] = {}
    interval: str = "1d"
    bars: int = Field(default=500, ge=50, le=5000)
    starting_cash: float = Field(default=1_000_000, gt=0)
    position_fraction: float = Field(default=1.0, gt=0, le=1)
    cost_bps: float = Field(default=5.0, ge=0)


@router.post("/backtest", response_model=BacktestResult)
def backtest(req: BacktestRequest, d: MarketDataProvider = Depends(deps.data_provider)):
    try:
        strat = get_strategy(req.strategy, **req.params)
        candles = d.history(req.symbol.upper(), req.interval, req.bars)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return run_backtest(strat, req.symbol.upper(), candles, req.starting_cash,
                        req.position_fraction, req.cost_bps)


@router.get("/paper/orders", response_model=list[Order])
def orders(b: Broker = Depends(deps.broker)):
    return b.orders()


@router.post("/paper/orders", response_model=Order)
def place_order(req: OrderRequest, b: Broker = Depends(deps.broker)):
    req.symbol = req.symbol.upper()
    return b.place_order(req)


@router.delete("/paper/orders/{order_id}", response_model=Order)
def cancel_order(order_id: str, b: Broker = Depends(deps.broker)):
    try:
        return b.cancel_order(order_id)
    except KeyError:
        raise HTTPException(404, "order not found")


@router.get("/paper/positions", response_model=list[Position])
def positions(b: Broker = Depends(deps.broker)):
    return b.positions()


@router.get("/paper/funds", response_model=Funds)
def funds(b: Broker = Depends(deps.broker)):
    return b.funds()


@router.post("/paper/reset")
def reset(b: Broker = Depends(deps.broker)):
    b.reset()
    return {"status": "reset"}
