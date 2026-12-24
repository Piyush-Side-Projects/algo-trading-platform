"""The desk: risk gate status and settings, Kite account (read-only), new-trade check-ins, management calls and
the journal. Nothing here places, modifies or cancels an order."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api import deps
from app.api.cloud_routes import quotes
from app.api.routes import _specs
from app.backtest.store import BundleStore, get_bundle_store
from app.broker import BrokerAccount, BrokerNotConnected
from app.broker.base import AccountFunds, AccountStatus, BrokerOrder, BrokerPosition, Fill, Holding, account_value
from app.calls.breakout import BuyOrder, describe, plan_orders
from app.calls.desk import CheckIn, CheckInAnswer, SyncResult, TradeDesk
from app.calls.manage import PositionCall
from app.calls.sizing import read_balance
from app.cloud.store import Store, get_store
from app.market_calendar import is_open
from app.report import build_report
from app.report.report import Report
from app.core.models import ParamSpec
from app.risk.gate import RiskGate, style_of
from app.risk.psychology import EMOTIONS, Emotions, Flag, GuardStatus, PsychParams, behaviour_flags
from app.risk.rules import LossStatus, RiskParams
from app.risk.tilt import SIGNS, TiltStatus, record_signs

router = APIRouter(prefix="/api")


# ---------- risk gate ----------

class GateRisk(BaseModel):
    params: RiskParams
    status: LossStatus


@router.get("/risk/params", response_model=list[ParamSpec])
def risk_params():
    return _specs(RiskParams)


@router.get("/risk", response_model=GateRisk)
def gate_risk(g: RiskGate = Depends(deps.fresh_gate)):
    return GateRisk(params=g.params, status=g.risk_status())


@router.put("/risk", response_model=GateRisk)
def set_gate_risk(p: RiskParams, d: TradeDesk = Depends(deps.desk)):
    d.set_params(p)  # saved, so the setting outlives a restart
    return GateRisk(params=d.gate.params, status=d.gate.risk_status())


@router.get("/risk/model-status")
def model_status(g: RiskGate = Depends(deps.fresh_gate)):
    """7-stage rollout: frozen rules version, trades on it, live vs backtest expectancy and the risk allowed now."""
    return g.model_status()


@router.get("/risk/guard", response_model=GuardStatus)
def guard(g: RiskGate = Depends(deps.fresh_gate)):
    return g.guard()


class TiltInfo(BaseModel):
    status: TiltStatus
    signs: dict[str, str]


@router.get("/risk/tilt", response_model=TiltInfo)
def tilt(g: RiskGate = Depends(deps.fresh_gate)):
    return TiltInfo(status=g.tilt(), signs=SIGNS)


# ---------- Kite account, read-only ----------

class KiteSnapshot(BaseModel):
    status: AccountStatus
    orders: list[BrokerOrder] = []
    trades: list[Fill] = []
    positions: list[BrokerPosition] = []
    holdings: list[Holding] = []
    funds: AccountFunds | None = None
    account_value: float | None = None  # cash + shares; calls are sized from it. None = not read, so no share count


@router.get("/kite", response_model=KiteSnapshot)
def kite(a: BrokerAccount = Depends(deps.account)):
    """Everything the app reads from Kite. While Kite is not connected: the status and empty lists, never made-up rows."""
    st = a.status()
    if not st.connected:
        return KiteSnapshot(status=st)
    try:
        funds, holdings, positions = a.funds(), a.holdings(), a.positions()
        return KiteSnapshot(status=st, orders=a.orders(), trades=a.trades(), positions=positions, holdings=holdings, funds=funds,
                            account_value=account_value(funds, holdings, positions))
    except BrokerNotConnected as e:
        return KiteSnapshot(status=st.model_copy(update={"connected": False, "message": str(e)}))


@router.post("/kite/sync", response_model=SyncResult)
def sync(d: TradeDesk = Depends(deps.desk)):
    """Read new fills from Kite, book them through the risk gate and queue a feelings check-in for each."""
    return d.sync()


# ---------- new-trade check-ins ----------

@router.get("/check-ins", response_model=list[CheckIn])
def check_ins(d: TradeDesk = Depends(deps.desk)):
    d.refresh()
    return list(d.pending.values())


@router.post("/check-ins/{check_in_id}", response_model=CheckIn)
def answer_check_in(check_in_id: str, a: CheckInAnswer, d: TradeDesk = Depends(deps.desk)):
    d.refresh()
    if check_in_id not in d.pending:
        raise HTTPException(404, "no such check-in")
    if a.emotion not in EMOTIONS:
        raise HTTPException(400, f"feelings are one of {EMOTIONS}")
    return d.answer(check_in_id, a)


# ---------- tonight's buys and the live rules ----------

class Buys(BaseModel):
    as_of: str | None = None  # the evening of the scan
    market: dict | None = None  # the Nifty 50 against its 50-day average: {"date", "nifty", "average", "rising"}
    note: str = ""  # why there can be no buys tonight
    orders: list[BuyOrder] = []


@router.get("/calls/buys", response_model=Buys)
def buys(g: RiskGate = Depends(deps.fresh_gate), a: BrokerAccount = Depends(deps.account), store: Store = Depends(get_store)):
    """The buys of the last evening scan for the next open, strongest first, sized from the real Kite account."""
    head, rows = store.latest_scan()
    if not head or "market" not in head:  # nothing stored, or a scan from before the live rules
        return Buys(as_of=head.get("as_of") if head else None, note="The new rules start with the next evening scan.")
    called, live = [r["symbol"] for r in rows if r.get("buy")], {}
    now = datetime.now(timezone.utc)
    if called and is_open(now):
        try:
            live = {q["symbol"]: q["ltp"] for q in quotes(",".join(called), store)["quotes"]}
        except HTTPException:  # no live prices: the evening's are shown
            live = {}
    orders = plan_orders(rows, g, read_balance(a) if called else None, now, live)
    return Buys(as_of=head["as_of"], market=head["market"], note=(head.get("sources") or {}).get("live_rules", ""), orders=orders)


class Evidence(BaseModel):
    """What the Test tab measured for the live rules: Nifty 500, 2 years, ₹1 lakh (backtest/lab.py)."""
    trades: int
    return_pct: float
    first_year_pct: float
    second_year_pct: float
    fall_pct: float | None = None
    random_low: float | None = None  # the same calls bought in random order: 1 in 10 did worse, the middle, 1 in 10 did better
    random_middle: float | None = None
    random_high: float | None = None
    tried: int  # how many setups were compared: the best of many always looks better than it is


class Strategy(BaseModel):
    rule: str
    base: dict
    on_top: list[dict]
    evidence: Evidence | None = None


@router.get("/strategy", response_model=Strategy)
def strategy(g: RiskGate = Depends(deps.fresh_gate), bundles: BundleStore = Depends(get_bundle_store)):
    """The live rules in words, with the numbers the code uses, and what the test measured for them."""
    out = Strategy(**describe(g.params))
    lab = ((bundles.load("lab") or {}).get("results") or {}).get("nifty500:24") or {}
    row = next((x for x in lab.get("stay_exits", []) if x["key"] == out.rule), None)
    if row:
        luck = next((x["order"] for x in lab.get("luck", []) if x["key"] == out.rule), {})
        out.evidence = Evidence(trades=row["trades"], return_pct=row["return_pct"], first_year_pct=row["first_half_pct"], second_year_pct=row["second_half_pct"],
                                fall_pct=(row.get("fall") or {}).get("pct"), random_low=luck.get("low"), random_middle=luck.get("middle"), random_high=luck.get("high"), tried=lab["tried"])
    return out


# ---------- management calls ----------

@router.get("/calls/positions", response_model=list[PositionCall])
def position_calls(d: TradeDesk = Depends(deps.desk)):
    """The current call for every open position, read from its chart."""
    return d.calls()


# ---------- journal ----------

class JournalRow(BaseModel):
    plan_id: str
    symbol: str
    style: str
    status: str  # open | closed
    opened_at: datetime
    closed_at: datetime | None = None
    result_r: float | None = None
    exit_reason: str | None = None
    warnings: list[str] = []
    gate_breaches: list[str] = []
    emotions: Emotions
    flags: list[Flag] = []
    tilt_signs: list[str] = []
    stages_passed: int | None = None
    rules_version: str | None = None
    adopted: bool = False  # a holding from before the app, measured from the day it was taken over
    kite_avg_price: float | None = None


class Journal(BaseModel):
    entries: list[JournalRow]
    emotions: list[str]


@router.get("/journal", response_model=Journal)
def journal(g: RiskGate = Depends(deps.fresh_gate)):
    """Every trade booked from Kite: result in R, exit, feelings before / during / after, broken gate rules and flags."""
    closed = {e.plan_id: e for e in g.journal}
    allr = list(g.records.values())
    rows = []
    for r in allr:
        if r.status not in ("open", "closed") or not r.opened_at:
            continue
        e, plan = closed.get(r.plan_id), g.plans[r.plan_id]
        rows.append(JournalRow(plan_id=r.plan_id, symbol=r.symbol, style=style_of(plan), status=r.status, opened_at=r.opened_at,
                               closed_at=r.closed_at, result_r=r.result_r, exit_reason=e.exit_reason if e else None,
                               warnings=e.warnings if e else [], gate_breaches=r.refusals, emotions=r.emotions,
                               flags=behaviour_flags(r, allr, g.params.risk_pct, g.params.big_win_r, PsychParams()),
                               tilt_signs=record_signs(r), stages_passed=plan.stages_passed, rules_version=plan.rules_version,
                               adopted=r.adopted, kite_avg_price=r.kite_avg_price))
    rows.sort(key=lambda x: x.opened_at, reverse=True)
    return Journal(entries=rows, emotions=list(EMOTIONS))


# ---------- report ----------

@router.get("/report", response_model=Report)
def report(d: TradeDesk = Depends(deps.desk), a: BrokerAccount = Depends(deps.account)):
    """Portfolio value, P&L, CAGR, alpha and drawdown against the Nifty 50, sector allocation and the call scorecard.
    How each number is worked out: app/report/report.py."""
    d.refresh()
    g, store, data = d.gate, get_store(), deps.data_provider()
    kite = None
    try:
        if a.status().connected:
            holdings = a.holdings()
            kite = {"holdings": holdings, "value": account_value(a.funds(), holdings, a.positions())}
    except BrokerNotConnected:
        kite = None
    pos = g.positions()

    def sector_of(sym: str) -> str | None:
        isin = store.isin_for(sym)
        return (store.instrument(isin) or {}).get("sector") if isin else None

    return build_report(records=list(g.records.values()), app_unrealised=sum(p.pnl for p in pos),
                        app_positions=[(p.symbol, p.quantity * p.ltp) for p in pos],
                        kite=kite, history=lambda s: data.history(s, "1d", 1300), calls=store.calls(limit=300, months=12),
                        sector_of=sector_of, risk=_edge_inputs(g))


def _edge_inputs(g) -> dict:
    p, ls, t = g.params, g.risk_status(), g.tilt()
    return {"risk_pct": p.risk_pct * t.risk_factor, "base_risk_pct": p.risk_pct, "big_win_r": p.big_win_r, "day_r": ls.day_r,
            "week_r": ls.week_r, "daily_limit_r": p.daily_limit_r, "weekly_limit_r": p.weekly_limit_r,
            "pause_after_losses": p.pause_after_losses}
