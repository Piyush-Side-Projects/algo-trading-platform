"""Execution endpoints (video 27): order book, slippage walk, order-type advice, stop realism, stop clusters.

Depth is not in candles. `depth="simulated"` builds a demo ladder around the last price; `depth="none"` assumes
nothing. A broker depth feed (Kite's 5-level market depth) plugs in later as another DepthProvider.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.analysis.pipeline import AnalysisRequest
from app.api import deps
from app.api.routes import _specs, analysis
from app.data import MarketDataProvider
from app.execution.advisor import Advice, ExecParams, ExecThresholds, Period, advise, example, period_at, stop_clusters
from app.execution.orderbook import Fill, Level, NoDepth, OrderBook, SimulatedDepth, walk
from app.risk.gate import RiskGate
from app.strategies import ParamSpec

router = APIRouter(prefix="/api/execution")


@router.get("/params", response_model=list[ParamSpec])
def exec_params_specs():
    return _specs(ExecThresholds)  # numeric thresholds; event_dates is a list edited on its own


@router.get("/settings", response_model=ExecParams)
def get_settings(b: RiskGate = Depends(deps.broker)):
    return b.exec_params


class SettingsUpdate(BaseModel):
    params: ExecParams
    depth: Literal["none", "simulated"] = "none"


@router.put("/settings", response_model=ExecParams)
def set_settings(u: SettingsUpdate, b: RiskGate = Depends(deps.broker), d: MarketDataProvider = Depends(deps.data_provider)):
    """Execution rules for the risk gate. `depth` picks the feed the gate's spread rule reads."""
    b.exec_params = u.params
    b.depth = SimulatedDepth(d) if u.depth == "simulated" else NoDepth()
    return b.exec_params


class CheckRequest(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL"] = "BUY"
    quantity: int = Field(100, gt=0)
    entry: float | None = Field(None, gt=0, description="Planned entry at a key level (limit price).")
    stop: float | None = Field(None, gt=0)
    interval: str = "1d"
    depth: Literal["none", "simulated"] = "simulated"
    thin: bool | None = Field(None, description="Force a thin book in the simulation; default follows the period.")
    params: ExecParams | None = None


class CheckResult(BaseModel):
    advice: Advice
    book: OrderBook | None
    gate_depth: str
    one_r: float


@router.post("/check", response_model=CheckResult)
def check(req: CheckRequest, b: RiskGate = Depends(deps.broker), d: MarketDataProvider = Depends(deps.data_provider)):
    p = req.params or b.exec_params
    now = b.clock()
    sym = req.symbol.upper()
    thin = period_at(now, p).thin if req.thin is None else req.thin
    try:
        book = SimulatedDepth(d).depth(sym, thin) if req.depth == "simulated" else None
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    a = analysis(AnalysisRequest(symbol=sym, interval=req.interval, bars=250), d)
    last = a.candles[-1].close
    clusters = stop_clusters(a.liquidity.pools, last, p.cluster_band_pct)
    one_r = b.inner.funds().equity * b.params.risk_pct / 100
    adv = advise(sym, req.side, req.quantity, now, p, book, req.entry, req.stop, one_r, clusters)
    return CheckResult(advice=adv, book=book, gate_depth=b.depth.name, one_r=round(one_r, 2))


class WalkRequest(BaseModel):
    side: Literal["BUY", "SELL"] = "BUY"
    quantity: float = Field(gt=0)
    levels: list[Level] = Field(min_length=1, description="The other side of the book, best price first.")
    reference: float = Field(gt=0, description="The price on the chart.")


@router.post("/walk", response_model=Fill)
def walk_book(req: WalkRequest):
    """A market order against a typed-in book: the video's slippage arithmetic for any numbers."""
    book = OrderBook(symbol="-", ts=datetime.now(timezone.utc), last=req.reference,
                     bids=req.levels if req.side == "SELL" else [], asks=req.levels if req.side == "BUY" else [], source="manual")
    return walk(book, req.side, req.quantity, req.reference)


class StatusResult(BaseModel):
    period: Period
    gate_depth: str
    thin_market_rule: int
    spread_rule: int


@router.get("/status", response_model=StatusResult)
def status(b: RiskGate = Depends(deps.broker)):
    p = b.exec_params
    return StatusResult(period=period_at(b.clock(), p), gate_depth=b.depth.name, thin_market_rule=p.thin_market_rule,
                        spread_rule=p.spread_rule)


@router.get("/example")
def video_example(equity: float = 1_000_000, risk_pct: float = 1.0, max_position_pct: float = 50):
    ex = example(equity, risk_pct)
    cap = equity * max_position_pct / 100
    for r in ex["rows"]:
        r["capped_shares"] = min(r["shares"], int(cap // r["entry"]))
    demo = ex["slippage_demo"]
    book = OrderBook(symbol="BTC", ts=datetime.now(timezone.utc), last=demo["chart"], bids=[],
                     asks=[Level(price=pr, qty=q) for pr, q in demo["levels"]], source="example")
    ex["slippage_fill"] = walk(book, "BUY", demo["qty"], demo["chart"]).model_dump()
    return ex

