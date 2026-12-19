"""Risk management endpoints (video 20): calculators, the pre-trade plan, the risk gate's loss limits and
stop moves, and analysis setups replayed in R with compounding 1R. No live orders are wired yet."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.analysis.pipeline import AnalysisRequest
from app.api import deps
from app.api.routes import _specs, analysis
from app.risk.gate import RiskGate
from app.data import MarketDataProvider
from app.core.models import Position
from app.risk.rules import (MANAGEMENT, ChecklistItem, Expectancy, LossStatus, RiskParams, RStep, SizeResult, StopResult,
                            StreakRow, check_stop, equity_in_r, expectancy, losing_streak, manage_trade, pre_trade_checklist,
                            recovery_needed, size_position)
from app.strategies import ParamSpec

router = APIRouter(prefix="/api")


@router.get("/risk/params", response_model=list[ParamSpec])
def risk_params():
    return _specs(RiskParams)


# ---------- pre-trade plan ----------

class PlanRequest(BaseModel):
    direction: str = Field("bullish", pattern="^(bullish|bearish)$")
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    target: float | None = None
    invalidation: float = Field(gt=0, description="Structural level that proves the idea wrong (zone edge, swing, OB edge).")
    sweep_extreme: float | None = Field(None, description="Wick of the liquidity sweep, if there was one.")
    avg_range: float | None = Field(None, description="Average candle range, for the too-tight / fixed-distance checks.")
    previous_stop: float | None = Field(None, description="The stop before a move, to catch widening.")
    equity: float | None = Field(None, description="Account equity in INR; default = broker account equity.")
    available_cash: float | None = Field(None, description="Cash for the trade; default = broker account cash.")
    lot_size: int = Field(1, ge=1)
    params: RiskParams | None = None


class PlanResult(BaseModel):
    size: SizeResult
    stop: StopResult
    loss: LossStatus
    checklist: list[ChecklistItem]
    ready: bool
    target_r: float | None = None
    target_pnl: float | None = None


@router.post("/risk/plan", response_model=PlanResult)
def plan(req: PlanRequest, b: RiskGate = Depends(deps.broker)):
    p = req.params or b.params
    f = b.funds()
    equity = req.equity if req.equity is not None else f.equity
    cash = req.available_cash if req.available_cash is not None else (f.cash if req.equity is None else equity)
    size = size_position(equity, req.entry, req.stop, p, cash, req.lot_size)
    st = check_stop(req.direction, req.entry, req.stop, req.invalidation, p, req.sweep_extreme, req.avg_range, req.previous_stop)
    loss = b.limits.status(b.clock(), p)
    cl = pre_trade_checklist(p, size, st, req.entry, req.stop, req.target, req.direction, loss)
    tr = abs(req.target - req.entry) / size.stop_distance if req.target is not None and size.stop_distance else None
    return PlanResult(size=size, stop=st, loss=loss, checklist=cl, ready=all(c.passed for c in cl),
                      target_r=round(tr, 2) if tr is not None else None,
                      target_pnl=round(size.shares * abs(req.target - req.entry), 2) if req.target is not None else None)


# ---------- calculators ----------

class ToolsRequest(BaseModel):
    risk_pct: float = Field(1.0, gt=0, le=50)
    compare_pct: float = Field(10.0, gt=0, le=50, description="The reckless risk % to compare against (video: 10%).")
    losses: int = Field(10, ge=1, le=50)
    win_rate: float = Field(40, ge=0, le=100)
    win_r: float = Field(2.0, gt=0, le=20)
    loss_r: float = Field(1.0, gt=0, le=5)
    trades: int = Field(100, ge=1, le=10000)


class RecoveryRow(BaseModel):
    drawdown_pct: float
    recovery_needed_pct: float


class ToolsResult(BaseModel):
    streak: list[StreakRow]
    streak_compare: list[StreakRow]
    recovery: list[RecoveryRow]
    expectancy: Expectancy


@router.post("/risk/tools", response_model=ToolsResult)
def tools(req: ToolsRequest):
    rec = [RecoveryRow(drawdown_pct=d, recovery_needed_pct=round(recovery_needed(d), 1)) for d in (5, 10, 20, 30, 40, 50, 65, 75, 90)]
    return ToolsResult(streak=losing_streak(req.losses, req.risk_pct), streak_compare=losing_streak(req.losses, req.compare_pct),
                       recovery=rec, expectancy=expectancy(req.win_rate, req.win_r, req.loss_r, req.trades, req.risk_pct))


# ---------- risk gate: loss limits and stops ----------

class GateRisk(BaseModel):
    params: RiskParams
    status: LossStatus


@router.get("/broker/risk", response_model=GateRisk)
def gate_risk(b: RiskGate = Depends(deps.broker)):
    return GateRisk(params=b.params, status=b.risk_status())


@router.put("/broker/risk", response_model=GateRisk)
def set_gate_risk(p: RiskParams, b: RiskGate = Depends(deps.broker)):
    b.params = p
    return GateRisk(params=b.params, status=b.risk_status())


class StopMove(BaseModel):
    stop: float = Field(gt=0)


@router.put("/broker/positions/{symbol}/stop", response_model=Position)
def move_stop(symbol: str, req: StopMove, b: RiskGate = Depends(deps.broker)):
    try:
        return b.set_stop(symbol.upper(), req.stop)
    except KeyError:
        raise HTTPException(404, "no open position in that symbol")
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- analysis setups in R ----------

class AccountRequest(AnalysisRequest):
    start_equity: float = Field(1_000_000, gt=0)
    risk: RiskParams = RiskParams()
    only_meaningful: bool = Field(True, description="Only setups with meaningful confluence (video 19).")


class AccountTrade(BaseModel):
    entry_index: int
    entry_ts: str
    direction: str
    zone: str
    grade: str
    entry: float
    stop: float
    target: float | None
    shares: int
    capital: float
    capped_by: str | None
    one_r: float
    outcome: str
    result_r: float
    pnl: float
    equity_after: float
    stop_moves: int


class AccountResult(BaseModel):
    management: str
    trades: list[AccountTrade]
    curve: list[RStep]
    net_r: float
    win_rate: float | None
    max_drawdown_pct: float
    longest_losing_streak: int
    open_trades: int


@router.post("/risk/account", response_model=AccountResult)
def account(req: AccountRequest, d: MarketDataProvider = Depends(deps.data_provider)):
    """Replay the chart's confluence setups one at a time, sized from equity at each entry, managed by the chosen rule."""
    a = analysis(req, d)
    cs, p = a.candles, req.risk
    setups = [s for s in a.confluence.setups if not req.only_meaningful or s.verdict == "meaningful confluence"]
    trades: list[AccountTrade] = []
    eq, busy_until, results, open_n = req.start_equity, -1, [], 0
    for s in sorted(setups, key=lambda x: x.entry_index):
        if s.entry_index <= busy_until:
            continue  # one trade at a time
        m = manage_trade(cs, s.direction, s.entry_index, s.entry, s.stop, s.target, a.internal.swings, p)
        if m.exit_index is None:
            open_n += 1
            continue  # still open: not a result yet
        sz = size_position(eq, s.entry, s.stop, p)
        one_r = eq * p.risk_pct / 100
        pnl = sz.shares * (m.exit_price - s.entry) * (1 if s.direction == "bullish" else -1)
        r_real = pnl / one_r if one_r else 0.0  # caps and whole shares can make it less than the trade's R
        eq += pnl
        results.append(r_real)
        busy_until = m.exit_index
        trades.append(AccountTrade(entry_index=s.entry_index, entry_ts=s.entry_ts.isoformat(), direction=s.direction,
                                   zone=f"{s.zone_kind} {s.bottom:,.2f}–{s.top:,.2f}", grade=s.grade, entry=s.entry, stop=s.stop,
                                   target=s.target, shares=sz.shares, capital=sz.capital_required, capped_by=sz.capped_by,
                                   one_r=round(one_r, 2), outcome=m.outcome, result_r=round(r_real, 3), pnl=round(pnl, 2),
                                   equity_after=round(eq, 2), stop_moves=len(m.stop_path) - 1))
    curve = equity_in_r(results, req.start_equity, p.risk_pct)  # same path: results are in R of equity at each entry
    peak, mdd, streak, worst = req.start_equity, 0.0, 0, 0
    for t in trades:
        peak = max(peak, t.equity_after)
        mdd = max(mdd, (1 - t.equity_after / peak) * 100)
        streak = streak + 1 if t.pnl < 0 else 0
        worst = max(worst, streak)
    wins = sum(1 for t in trades if t.pnl > 0)
    return AccountResult(management=MANAGEMENT[p.management], trades=trades, curve=curve, net_r=round(sum(results), 2),
                         win_rate=round(wins / len(trades) * 100, 1) if trades else None, max_drawdown_pct=round(mdd, 2),
                         longest_losing_streak=worst, open_trades=open_n)
