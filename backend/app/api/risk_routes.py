"""Risk management endpoints (video 20): calculators, the pre-trade plan, the risk gate's loss limits and
stop moves, and analysis setups replayed in R with compounding 1R. No live orders are wired yet."""
from datetime import datetime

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


# ---------- trade plans and management (video 21) ----------

from app.analysis.structure import analyze_structure  # noqa: E402
from app.risk.gate import style_of  # noqa: E402
from app.risk.management import (STYLES, Amendment, AmendResult, Lifecycle, ManagementRules, PartialCase, TradePlan,  # noqa: E402
                                 partial_maths, plan_for_setup, simulate_plan, video_example)


@router.post("/broker/plans", response_model=TradePlan)
def create_plan(plan: TradePlan, b: RiskGate = Depends(deps.broker)):
    """Rule zero: write entry, stop, targets and management rules before the order. Locked once it fills."""
    return b.create_plan(plan)


@router.get("/broker/plans", response_model=list[TradePlan])
def list_plans(b: RiskGate = Depends(deps.broker)):
    return sorted(b.plans.values(), key=lambda p: p.created_at, reverse=True)


@router.put("/broker/plans/{plan_id}", response_model=AmendResult)
def amend(plan_id: str, a: Amendment, b: RiskGate = Depends(deps.broker)):
    if plan_id not in b.plans:
        raise HTTPException(404, "no such plan")
    return b.amend(plan_id, a)


class StyleStats(BaseModel):
    style: str
    trades: int
    win_rate: float | None
    total_r: float
    avg_r: float | None
    max_drawdown_r: float
    best_r: float | None
    worst_r: float | None


def _stats(style: str, rs: list[float]) -> StyleStats:
    cum, peak, mdd = 0.0, 0.0, 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        mdd = max(mdd, peak - cum)
    n = len(rs)
    return StyleStats(style=style, trades=n, win_rate=round(sum(r > 0 for r in rs) / n * 100, 1) if n else None,
                      total_r=round(sum(rs), 2), avg_r=round(sum(rs) / n, 3) if n else None, max_drawdown_r=round(mdd, 2),
                      best_r=round(max(rs), 2) if n else None, worst_r=round(min(rs), 2) if n else None)


class PartialsRequest(BaseModel):
    partial_pct: float = Field(50, gt=0, lt=100)
    partial_at_r: float = Field(1.0, gt=0, le=10)
    target_r: float = Field(3.0, gt=0, le=20)


@router.post("/risk/partials", response_model=list[PartialCase])
def partials(req: PartialsRequest):
    return partial_maths(req.partial_pct, req.partial_at_r, req.target_r)


class ExampleResult(BaseModel):
    plan: TradePlan
    candles: list
    lifecycle: Lifecycle


@router.get("/risk/example/{case}", response_model=ExampleResult)
def example(case: str):
    if case not in ("A", "B"):
        raise HTTPException(404, "case is A or B")
    plan, cs, shares = video_example(case)
    return ExampleResult(plan=plan, candles=[c.model_dump() for c in cs], lifecycle=simulate_plan(plan, cs, 0, shares))


class StylesRequest(AnalysisRequest):
    rules: ManagementRules = ManagementRules()
    partial_at_r: float = Field(1.0, gt=0, le=10)
    partial_pct: float = Field(50, gt=0, lt=100)
    exit_zone_close: bool = Field(True, description="Exit early on a close back through the setup's zone.")
    risk: RiskParams = RiskParams()


class StyleTrade(BaseModel):
    entry_ts: str
    zone: str
    direction: str
    results: dict[str, float]
    exits: dict[str, str]


class StylesResult(BaseModel):
    stats: list[StyleStats]
    trades: list[StyleTrade]
    timeframe: str
    note: str


@router.post("/risk/styles", response_model=StylesResult)
def styles(req: StylesRequest, d: MarketDataProvider = Depends(deps.data_provider)):
    """Replay every meaningful confluence setup on the chart under each management style, on the chart's own
    (entry) timeframe structure, and compare the results in R."""
    a = analysis(req, d)
    cs = a.candles
    ext = a.external if a.external.swings else analyze_structure(cs)
    setups = [s for s in a.confluence.setups if s.verdict == "meaningful confluence" and s.target is not None]
    per: dict[str, list[float]] = {k: [] for k in STYLES}
    rows: list[StyleTrade] = []
    for s in sorted(setups, key=lambda x: x.entry_index):
        rules = req.rules.model_copy(update={"timeframe": req.interval,
                                             "exit_zone_close": (s.bottom if s.direction == "bullish" else s.top) if req.exit_zone_close else None})
        res, ex = {}, {}
        for name, st in STYLES.items():
            st = {**st, "partial_pct": req.partial_pct if st["partial_pct"] else 0}
            plan = plan_for_setup(a.symbol, s.direction, s.entry, s.stop, s.target, st, rules, req.partial_at_r,
                                  s.range_low, s.range_high)
            shares = max(1, size_position(1_000_000, s.entry, s.stop, req.risk.model_copy(update={"max_position_pct": 100})).shares)
            life = simulate_plan(plan, cs, s.entry_index, shares, ext.swings, ext.events)
            if life.exit_reason == "still open at the last candle":
                continue
            per[name].append(life.result_r)
            res[name], ex[name] = life.result_r, life.exit_reason
        if res:
            rows.append(StyleTrade(entry_ts=s.entry_ts.isoformat(), zone=f"{s.zone_kind} {s.bottom:,.2f}–{s.top:,.2f}",
                                   direction=s.direction, results=res, exits=ex))
    n = max((len(v) for v in per.values()), default=0)
    return StylesResult(stats=[_stats(k, v) for k, v in per.items()], trades=rows, timeframe=req.interval,
                        note=f"{n} closed setup(s) on this chart. The video says to run one style for 30 to 50 trades "
                             "before judging; this sample is too small to choose a style from, and the data is simulated.")


# ---------- trading psychology (video 22) ----------

from app.risk.psychology import (EMOTIONS, Emotions, Fingerprint, Flag, GuardStatus, PsychParams, TraderRun,  # noqa: E402
                                 TradeRecord, behaviour_flags, fingerprint, three_traders)


@router.get("/broker/guard", response_model=GuardStatus)
def guard(b: RiskGate = Depends(deps.broker)):
    return b.guard()


@router.delete("/broker/plans/{plan_id}", response_model=TradePlan)
def cancel_plan(plan_id: str, b: RiskGate = Depends(deps.broker)):
    if plan_id not in b.plans:
        raise HTTPException(404, "no such plan")
    try:
        return b.cancel_plan(plan_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.put("/broker/plans/{plan_id}/emotions", response_model=TradeRecord)
def set_emotions(plan_id: str, e: Emotions, b: RiskGate = Depends(deps.broker)):
    if plan_id not in b.records:
        raise HTTPException(404, "no such plan")
    for v in (e.before, e.during, e.after):
        if v not in (None, "") and v not in EMOTIONS:
            raise HTTPException(400, f"feelings are one of {EMOTIONS}")
    return b.set_emotions(plan_id, e)


class LogRow(BaseModel):
    record: TradeRecord
    flags: list[Flag]


class Psychology(BaseModel):
    guard: GuardStatus
    log: list[LogRow]
    fear_count: int
    greed_count: int
    by_code: dict[str, int]


def _all_flags(b: RiskGate, p: PsychParams) -> dict[str, list[Flag]]:
    allr = list(b.records.values())
    return {r.plan_id: behaviour_flags(r, allr, b.params.risk_pct, b.params.big_win_r, p) for r in allr}


@router.post("/broker/psychology", response_model=Psychology)
def psychology(p: PsychParams = PsychParams(), b: RiskGate = Depends(deps.broker)):
    recs = sorted(b.records.values(), key=lambda r: r.created_at, reverse=True)
    flags = _all_flags(b, p)
    every = [f for fs in flags.values() for f in fs]
    codes: dict[str, int] = {}
    for f in every:
        codes[f.code] = codes.get(f.code, 0) + 1
    return Psychology(guard=b.guard(), log=[LogRow(record=r, flags=flags[r.plan_id]) for r in recs],
                      fear_count=sum(f.side == "fear" for f in every), greed_count=sum(f.side == "greed" for f in every),
                      by_code=codes)


class JournalRow(BaseModel):
    """One trade in the trade journal (video 21), with its feelings (video 22) on the same row."""
    plan_id: str
    symbol: str
    style: str
    status: str  # open | closed
    opened_at: datetime
    closed_at: datetime | None = None
    result_r: float | None = None
    exit_reason: str | None = None
    warnings: list[str] = []
    emotions: Emotions
    flags: list[Flag] = []
    tilt_signs: list[str] = []
    tag: str | None = None
    suggested_tag: str = "plan"
    triggers: list[str] = []
    # Video 31: the stage record of a 7-stage-model trade, kept on the journal row.
    entry_model: str | None = None
    stages_passed: int | None = None
    first_failed_stage: str | None = None
    rules_version: str | None = None


class Journal(BaseModel):
    entries: list[JournalRow]
    by_style: list[StyleStats]
    fingerprint: Fingerprint
    emotions: list[str]
    note: str


def _stage_fields(plan) -> dict:
    return {"entry_model": plan.entry_model, "stages_passed": plan.stages_passed, "first_failed_stage": plan.first_failed_stage,
            "rules_version": plan.rules_version}


@router.get("/broker/model-status")
def model_status(b: RiskGate = Depends(deps.broker)):
    """Video 31 rollout: frozen rules version, 7-stage trades on it, live vs backtest expectancy and the risk allowed now."""
    return b.model_status()


@router.get("/broker/journal", response_model=Journal)
def journal(b: RiskGate = Depends(deps.broker)):
    """The trade journal: every opened trade, its style, result, exit, feelings before / during / after, fear and
    greed flags, the comparison by management style and the emotional fingerprint."""
    closed = {e.plan_id: e for e in b.journal}
    flags = _all_flags(b, PsychParams())
    rows = []
    for r in b.records.values():
        if r.status not in ("open", "closed") or not r.opened_at:
            continue
        e = closed.get(r.plan_id)
        rows.append(JournalRow(plan_id=r.plan_id, symbol=r.symbol, style=style_of(b.plans[r.plan_id]), status=r.status,
                               opened_at=r.opened_at, closed_at=r.closed_at, result_r=r.result_r,
                               exit_reason=e.exit_reason if e else None, warnings=e.warnings if e else [],
                               emotions=r.emotions, flags=flags.get(r.plan_id, []), tilt_signs=record_signs(r), tag=r.tag,
                               suggested_tag="tilt" if record_signs(r) else "plan", triggers=r.triggers,
                               **_stage_fields(b.plans[r.plan_id])))
    rows.sort(key=lambda x: x.opened_at, reverse=True)
    styles: dict[str, list[float]] = {}
    for e in b.journal:
        styles.setdefault(e.style, []).append(e.result_r)
    n = len(b.journal)
    return Journal(entries=rows, by_style=[_stats(k, v) for k, v in styles.items()],
                   fingerprint=fingerprint(list(b.records.values()), flags), emotions=list(EMOTIONS),
                   note=f"{n} closed trade(s). Video 21: keep one style for 30 to 50 trades before judging it. "
                        "Log how you felt before, during and after each trade (video 22).")


@router.get("/risk/psych-params", response_model=list[ParamSpec])
def psych_params():
    return _specs(PsychParams)


class ThreeTraders(BaseModel):
    candles: list
    traders: list[TraderRun]


@router.get("/risk/three-traders", response_model=ThreeTraders)
def traders():
    cs, runs = three_traders()
    return ThreeTraders(candles=[c.model_dump() for c in cs], traders=runs)



# ---------- revenge trading and tilt (video 23) ----------

from app.risk.tilt import (MANUAL_SIGNS, SIGNS, TRIGGERS, ComparisonRow, DoublingResult, TiltStatus, TriggerRule,  # noqa: E402
                           doubling_down, record_signs, revenge_vs_planned)


class TiltInfo(BaseModel):
    status: TiltStatus
    signs: dict[str, str]
    manual_signs: list[str]
    triggers: list[str]
    rules: list[TriggerRule]


@router.get("/broker/tilt", response_model=TiltInfo)
def tilt(b: RiskGate = Depends(deps.broker)):
    return TiltInfo(status=b.tilt(), signs=SIGNS, manual_signs=list(MANUAL_SIGNS), triggers=list(TRIGGERS), rules=b.trigger_rules)


@router.put("/broker/trigger-rules", response_model=list[TriggerRule])
def set_rules(rules: list[TriggerRule], b: RiskGate = Depends(deps.broker)):
    b.trigger_rules = rules
    return b.trigger_rules


class TiltMark(BaseModel):
    manual: list[str] | None = None
    triggers: list[str] | None = None
    tag: str | None = Field(None, pattern="^(plan|tilt|)$")


@router.put("/broker/plans/{plan_id}/tilt", response_model=TradeRecord)
def mark_tilt(plan_id: str, m: TiltMark, b: RiskGate = Depends(deps.broker)):
    if plan_id not in b.records:
        raise HTTPException(404, "no such plan")
    if m.manual and any(x not in MANUAL_SIGNS for x in m.manual):
        raise HTTPException(400, f"manual signs are {MANUAL_SIGNS}")
    return b.set_tilt(plan_id, m.manual, m.triggers, m.tag)


class DoublingRequest(BaseModel):
    equity: float = Field(1_000_000, gt=0)
    start_risk_pct: float = Field(1.0, gt=0, le=10)
    multiplier: float = Field(2.0, ge=1, le=5)
    losses: int = Field(4, ge=1, le=10)


@router.post("/risk/doubling", response_model=DoublingResult)
def doubling(req: DoublingRequest):
    return doubling_down(req.equity, req.start_risk_pct, req.multiplier, req.losses)


@router.get("/risk/revenge-vs-planned", response_model=list[ComparisonRow])
def revenge():
    return revenge_vs_planned()


# ---------- premium vs discount (video 24) ----------

@router.get("/risk/location")
def location_examples(equity: float = 1_000_000, risk_pct: float = 1.0, max_position_pct: float = 50):
    """The video's two traders (same range, same risk, premium vs discount) and its full 4H example, in INR and R."""
    from app.analysis.breaks import break_examples
    from app.analysis.breakers import breaker_example
    from app.analysis.inducement import inducement_example
    from app.analysis.power_of_three import amd_example
    from app.analysis.ote import ote_example
    from app.analysis.seven_stage import seven_stage_example
    from app.analysis.premium_discount import location_comparison, location_example
    if equity <= 0 or not 0.1 <= risk_pct <= 5:
        raise HTTPException(400, "equity must be positive and risk_pct 0.1 to 5")
    return {"comparison": location_comparison(equity, risk_pct), "example": location_example(equity, risk_pct, max_position_pct),
            "inducement": inducement_example(equity, risk_pct), "breaker": breaker_example(equity, risk_pct, max_position_pct),
            "breaks": break_examples(equity, risk_pct, max_position_pct),
            "amd": amd_example(equity, risk_pct, max_position_pct), "ote": ote_example(equity, risk_pct, max_position_pct),
            "seven_stage": seven_stage_example(equity, risk_pct, max_position_pct)}
