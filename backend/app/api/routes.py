from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.analysis import CandleParams, StructureParams
from app.analysis.fvg import FvgParams
from app.analysis.liquidity import LiquidityParams
from app.analysis.orderblocks import OrderBlockParams
from app.analysis.phase import PhaseParams
from app.analysis.zone_read import ZoneReadParams
<<<<<<< HEAD
from app.analysis.level_book import BookParams
=======
>>>>>>> origin/main
from app.analysis.resample import HTF_FOR, htf_candles, weekly
from app.analysis.sessions import SessionParams
from app.analysis.structure import BosParams, ChochParams
from app.analysis.volume import VolumeParams
from app.analysis.mtf import ALIGN_STEP, resample
from app.analysis.orderflow import OrderFlowParams
from app.analysis.supplydemand import SupplyDemandParams
from app.analysis.confluence import ConfluenceParams
from app.analysis.premium_discount import PdParams
from app.analysis.inducement import InducementParams
from app.analysis.breaks import BreakParams
from app.analysis.breakers import BreakerParams
from app.analysis.power_of_three import AmdParams
from app.analysis.ote import OteParams
from app.analysis.seven_stage import StageParams
from app.analysis.pipeline import AnalysisRequest, AnalysisResult, build_analysis
from app.api import deps
from app.config import settings
from app.core.models import Candle, ParamSpec, Quote
from app.data import MarketDataProvider

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict[str, Any]:
    st = deps.account().status()
    return {"status": "ok", "data_provider": settings.data_provider, "broker": st.broker, "broker_connected": st.connected,
            "places_orders": False, "currency": settings.currency}


@router.get("/watchlist", response_model=list[Quote])
def watchlist(d: MarketDataProvider = Depends(deps.data_provider)):
    # On AWS the candles come from the evening job, so before its first run (or for a symbol it hasn't stored yet)
    # there is nothing to quote: skip those instead of failing the whole list, which the UI reads as "offline".
    out = []
    for s in settings.watchlist:
        try:
            out.append(d.quote(s))
        except ValueError:
            continue
    return out


@router.get("/history/{symbol}", response_model=list[Candle])
def history(symbol: str, interval: str = "1d", bars: int = 250,
            d: MarketDataProvider = Depends(deps.data_provider)):
    try:
        return d.history(symbol.upper(), interval, min(max(bars, 10), 2000))
    except ValueError as e:
        raise HTTPException(400, str(e))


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
    order_flow: list[ParamSpec]
    supply_demand: list[ParamSpec]
    confluence: list[ParamSpec]
    premium_discount: list[ParamSpec]
    inducement: list[ParamSpec]
    breaks: list[ParamSpec]
    breakers: list[ParamSpec]
    amd: list[ParamSpec]
    ote: list[ParamSpec]
    seven_stage: list[ParamSpec]
    phase: list[ParamSpec] = []
    zone_read: list[ParamSpec] = []
<<<<<<< HEAD
    book: list[ParamSpec] = []
=======
>>>>>>> origin/main


@router.get("/analysis/params", response_model=AnalysisParams)
def analysis_params():
    """Every tunable threshold with its default, so the UI can build the settings form."""
    return AnalysisParams(candle=_specs(CandleParams), structure=_specs(StructureParams), choch=_specs(ChochParams), bos=_specs(BosParams), liquidity=_specs(LiquidityParams),
                          order_blocks=_specs(OrderBlockParams), fvg=_specs(FvgParams), volume=_specs(VolumeParams), sessions=_specs(SessionParams), order_flow=_specs(OrderFlowParams), supply_demand=_specs(SupplyDemandParams), confluence=_specs(ConfluenceParams),
                          premium_discount=_specs(PdParams), inducement=_specs(InducementParams),
<<<<<<< HEAD
                          breakers=_specs(BreakerParams), breaks=_specs(BreakParams), amd=_specs(AmdParams), ote=_specs(OteParams), seven_stage=_specs(StageParams), phase=_specs(PhaseParams), zone_read=_specs(ZoneReadParams), book=_specs(BookParams))
=======
                          breakers=_specs(BreakerParams), breaks=_specs(BreakParams), amd=_specs(AmdParams), ote=_specs(OteParams), seven_stage=_specs(StageParams), phase=_specs(PhaseParams), zone_read=_specs(ZoneReadParams))
>>>>>>> origin/main


@router.post("/analysis", response_model=AnalysisResult)
def analysis(req: AnalysisRequest, d: MarketDataProvider = Depends(deps.data_provider)):
    sym = req.symbol.upper()
    if req.interval == "4h":
        # NSE has no native 4H: build it (and its higher timeframe) from 1H bars, two session blocks a day.
        base = d.history(sym, "1h", 5000)
        candles = resample(base, "4h").candles[-req.bars:]
        htf = "1d" if req.htf == "auto" else None if req.htf == "off" else req.htf
        if htf not in (None, "1d", "1w"):
            raise HTTPException(400, "On 4H the higher timeframe must be 1d, 1w or off")
        hdata = (htf, resample(base, htf).candles, ALIGN_STEP[htf]) if htf else None
        return build_analysis(sym, "4h", candles, req, hdata)
    if req.interval == "1w":
        # Weekly (the swing HTF) is built from daily bars, Monday-based IST weeks. Nothing above it yet, so no HTF.
        candles = weekly(d.history(sym, "1d", 5000))[-req.bars:]
        return build_analysis(sym, "1w", candles, req, None)
    try:
        candles = d.history(sym, req.interval, req.bars)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # Higher-timeframe alignment uses the next timeframe up from the data provider.
    htf = HTF_FOR.get(req.interval) if req.htf == "auto" else None if req.htf == "off" else req.htf
    hdata = None
    if htf:
        try:
            hc, step = htf_candles(d, sym, htf, candles[0].ts)
        except ValueError as e:
            raise HTTPException(400, str(e))
        hdata = (htf, hc, step)
    return build_analysis(sym, req.interval, candles, req, hdata)


class StageBacktestRequest(AnalysisRequest):
    symbol: str = ""
    symbols: list[str] | None = Field(default=None, description="Symbols to scan (default: the watchlist).")
    bars: int = Field(default=1000, ge=50, le=2000)


@router.post("/analysis/seven-stage/backtest")
def seven_stage_backtest(req: StageBacktestRequest, d: MarketDataProvider = Depends(deps.data_provider)):
    """Rollout step 1: scan the symbols, keep the setups that pass all 7 stages, in time order, and report the
    first `backtest_setups` (50) in R with the rules version they were found under."""
    from app.analysis.seven_stage import rollout_backtest, rules_version
    rows = []
    for sym in (req.symbols or settings.watchlist):
        res = analysis(req.model_copy(update={"symbol": sym}), d)
        for s in res.seven_stage.setups:
            if s.first_failed is None and s.result_r is not None and s.entry_index is not None:
                rows.append({"symbol": sym, "ts": res.candles[s.entry_index].ts, "entry": s.entry, "stop": s.stop, "r_t1": s.r_t1,
                             "r_final": s.r_final, "outcome": s.outcome, "result_r": s.result_r})
    rows.sort(key=lambda x: x["ts"])
    n = req.seven_stage.backtest_setups
    return {"interval": req.interval, "rules_version": rules_version(req.seven_stage, req.ote), "symbols": req.symbols or settings.watchlist,
            "stats": rollout_backtest([x["result_r"] for x in rows], n), "trades": rows[:n],
            "note": "Simulated data: replace with real NSE history before trusting the numbers. Set backtest_expectancy_r "
                    "(PUT /api/risk) to unlock the scale-up from 0.5% to 1% once live results match."}
