from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.analysis import (CandleAnalysis, CandleParams, StructureParams, StructureResult,
                          analyze_candles, analyze_structure, internal_realignments)
from app.analysis.liquidity import LiquidityParams, LiquidityResult, analyze_liquidity
from app.analysis.fvg import INTERVAL_MINUTES, Fvg, FvgParams, analyze_fvgs
from app.analysis.volume import VolumeParams, VolumeResult, analyze_volume
from app.analysis.sessions import SessionParams, SessionResult, analyze_sessions
from app.analysis.orderblocks import OrderBlock, OrderBlockParams, analyze_order_blocks
from app.analysis.resample import HTF_FOR, htf_candles
from app.analysis.structure import Alignment, BosParams, ChochParams, annotate_htf, htf_lookup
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


def _specs(model: type[BaseModel]) -> list[ParamSpec]:
    out = []
    for name, f in model.model_fields.items():
        bounds = {type(m).__name__: m for m in f.metadata}
        lo = bounds.get("Ge"); hi = bounds.get("Le")
        out.append(ParamSpec(name=name, type="int" if f.annotation is int else "float", default=f.default,
                             min=lo.ge if lo else None, max=hi.le if hi else None, description=f.description or ""))
    return out


class AnalysisParams(BaseModel):
    candle: list[ParamSpec]
    structure: list[ParamSpec]
    choch: list[ParamSpec]
    bos: list[ParamSpec]
    liquidity: list[ParamSpec]
    order_blocks: list[ParamSpec]
    fvg: list[ParamSpec]
    volume: list[ParamSpec]
    sessions: list[ParamSpec]


@router.get("/analysis/params", response_model=AnalysisParams)
def analysis_params():
    """Every tunable threshold with its default, so the UI can build the settings form."""
    return AnalysisParams(candle=_specs(CandleParams), structure=_specs(StructureParams), choch=_specs(ChochParams), bos=_specs(BosParams), liquidity=_specs(LiquidityParams),
                          order_blocks=_specs(OrderBlockParams), fvg=_specs(FvgParams), volume=_specs(VolumeParams), sessions=_specs(SessionParams))


class AnalysisRequest(BaseModel):
    symbol: str
    interval: str = "1d"
    bars: int = Field(default=250, ge=20, le=2000)
    candle: CandleParams = CandleParams()
    structure: StructureParams = StructureParams()
    choch: ChochParams = ChochParams()
    bos: BosParams = BosParams()
    liquidity: LiquidityParams = LiquidityParams()
    order_blocks: OrderBlockParams = OrderBlockParams()
    fvg: FvgParams = FvgParams()
    volume: VolumeParams = VolumeParams()
    sessions: SessionParams = SessionParams()
    htf: str = Field(default="auto", description='Higher timeframe for alignment: "auto", "off", or an interval like "1d".')


class AnalysisResult(BaseModel):
    symbol: str
    interval: str
    candles: list[Candle]
    candle_analysis: list[CandleAnalysis]
    external: StructureResult
    internal: StructureResult
    realignments: list[Alignment]
    htf_interval: str | None = None
    htf_trend: str | None = None
    liquidity: LiquidityResult
    order_blocks: list[OrderBlock]
    fvgs: list[Fvg]
    volume: VolumeResult
    sessions: SessionResult


@router.post("/analysis", response_model=AnalysisResult)
def analysis(req: AnalysisRequest, d: MarketDataProvider = Depends(deps.data_provider)):
    try:
        candles = d.history(req.symbol.upper(), req.interval, req.bars)
    except ValueError as e:
        raise HTTPException(400, str(e))
    s = req.structure
    levels = (s.intermediate_min_candles, s.major_min_candles)
    external = analyze_structure(candles, s.resolved_swing_length(req.interval), s.choch_to_reverse, *levels,
                                 req.choch, req.bos)
    internal = analyze_structure(candles, s.internal_swing_length, s.choch_to_reverse, *levels, req.choch, req.bos)

    # Higher-timeframe alignment (video 10): structure on the next timeframe up, as of each event.
    htf = HTF_FOR.get(req.interval) if req.htf == "auto" else None if req.htf == "off" else req.htf
    htf_trend = trend_at = None
    if htf:
        try:
            hc, step = htf_candles(d, req.symbol.upper(), htf, candles[0].ts)
        except ValueError as e:
            raise HTTPException(400, str(e))
        h = analyze_structure(hc, s.resolved_swing_length(htf), s.choch_to_reverse, *levels, req.choch, req.bos)
        annotate_htf(external, h, hc, step)
        annotate_htf(internal, h, hc, step)
        htf_trend = h.trend
        trend_at = htf_lookup(h, hc, step)
    liquidity = analyze_liquidity(candles, external.swings, req.liquidity, req.choch.snapback_candles)
    fvgs = analyze_fvgs(candles, req.interval, external.events, external.trend_by_bar, req.fvg, trend_at)
    order_blocks = analyze_order_blocks(candles, external.swings, external.events, liquidity.sweeps,
                                        external.trend_by_bar, req.order_blocks, trend_at, fvgs)
    volume = analyze_volume(candles, external.events, liquidity.sweeps, fvgs, external.trend_by_bar,
                            external.trend, req.volume)
    sessions = analyze_sessions(candles, INTERVAL_MINUTES.get(req.interval, 24 * 60), external.swings, req.sessions,
                                req.volume.lookback)
    return AnalysisResult(symbol=req.symbol.upper(), interval=req.interval, candles=candles,
                          candle_analysis=analyze_candles(candles, req.candle), external=external,
                          internal=internal, realignments=internal_realignments(external, internal),
                          htf_interval=htf, htf_trend=htf_trend,
                          liquidity=liquidity, order_blocks=order_blocks, fvgs=fvgs, volume=volume, sessions=sessions)
