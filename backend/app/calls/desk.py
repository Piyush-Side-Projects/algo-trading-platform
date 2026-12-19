"""Trade desk: watches the Kite account for new fills, books them through the risk gate, asks for the feelings
check-in, and gives the management call for every open position.

Kite is read-only here. A new BUY fill is matched to the symbol's current entry call (the 7-stage setup on the
Daily chart), which becomes the trade's plan; a SELL fill is booked as an exit, with the reason taken from the
management call it followed (or none, which the journal flags).
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime
from typing import Callable, Literal

from pydantic import BaseModel, Field

from app.analysis.pipeline import AnalysisResult
from app.broker.base import BrokerAccount, BrokerNotConnected, Fill
from app.calls.manage import PositionCall, entry_index, manage_position, untracked_call
from app.core.models import OrderRequest, Side
from app.risk.gate import RiskGate
from app.risk.management import ManagementRules, TargetLeg, TradePlan

Phase = Literal["before", "during", "after"]
PARTIAL_PCT = 50


class CheckIn(BaseModel):
    """The short dialog shown when a new trade is seen on Kite."""
    id: str
    plan_id: str | None
    symbol: str
    phase: Phase  # before = a new entry, during = a partial exit, after = the trade closed
    side: Side
    quantity: int
    price: float
    ts: datetime | None
    message: str  # what the gate made of the fill (risk in R, result, broken rule)


class CheckInAnswer(BaseModel):
    emotion: str
    note: str = Field("", max_length=300)


class SyncResult(BaseModel):
    connected: bool
    message: str
    new_fills: int = 0
    check_ins: list[CheckIn] = []


def plan_from_call(symbol: str, a: AnalysisResult, rules_version: str | None = None) -> TradePlan | None:
    """The trade plan for a long entry from the symbol's current 7-stage setup: its entry, stop, T1 (half off) and
    final target. None when the chart has no complete long setup."""
    s = a.seven_stage.current
    if s is None or s.direction != "bullish" or s.entry is None or s.stop is None or s.stop >= s.entry:
        return None
    legs = []
    final = s.final if s.final is not None and s.final > s.entry else s.t1
    if final is None or final <= s.entry:
        return None
    if s.t1 is not None and s.entry < s.t1 < final:
        legs.append(TargetLeg(price=round(s.t1, 2), close_pct=PARTIAL_PCT, label="T1"))
    legs.append(TargetLeg(price=round(final, 2), close_pct=100, label="final target"))
    return TradePlan(symbol=symbol, direction="bullish", entry=round(s.entry, 2), stop=round(s.stop, 2), targets=legs,
                     rules=ManagementRules(timeframe=a.interval, stop_mode="trail_structure"), setup_grade=None,
                     checklist_done=True, entry_model="seven_stage", stages_passed=s.passed, first_failed_stage=s.first_failed,
                     rules_version=rules_version or a.seven_stage.rules_version)


class TradeDesk:
    def __init__(self, account: BrokerAccount, gate: RiskGate, chart: Callable[[str], AnalysisResult]) -> None:
        self.account, self.gate, self.chart = account, gate, chart
        self._lock = threading.Lock()
        self._seen: set[str] = set()
        self._entry_qty: dict[str, int] = {}  # plan id -> shares bought
        self.pending: dict[str, CheckIn] = {}

    def sync(self) -> SyncResult:
        st = self.account.status()
        if not st.connected:
            return SyncResult(connected=False, message=st.message, check_ins=list(self.pending.values()))
        try:
            fills = self.account.trades()
        except BrokerNotConnected as e:
            return SyncResult(connected=False, message=str(e), check_ins=list(self.pending.values()))
        n = 0
        with self._lock:
            for f in sorted(fills, key=lambda x: (x.filled_at or datetime.min, x.trade_id)):
                if f.trade_id in self._seen:
                    continue
                self._seen.add(f.trade_id)
                self.book(f)
                n += 1
        return SyncResult(connected=True, message=st.message, new_fills=n, check_ins=list(self.pending.values()))

    def book(self, f: Fill) -> CheckIn:
        """Book one fill through the gate and queue its check-in."""
        g = self.gate
        if f.side == Side.BUY:
            plan = g.open_plan_for(f.symbol)
            phase: Phase = "before"
            if plan is None:
                p = plan_from_call(f.symbol, self.chart(f.symbol))
                plan = g.create_plan(p) if p else None
            o = g.record_trade(OrderRequest(symbol=f.symbol, side=Side.BUY, quantity=f.quantity, plan_id=plan.id if plan else None), f.price, f.filled_at)
            if plan:
                self._entry_qty[plan.id] = self._entry_qty.get(plan.id, 0) + f.quantity
        else:
            plan = g.open_plan_for(f.symbol)
            reason = None
            if plan:
                call = self.call_for(plan)
                reason = call.exit_reason if call.action in ("exit", "book_partial") else None
            o = g.record_trade(OrderRequest(symbol=f.symbol, side=Side.SELL, quantity=f.quantity, exit_reason=reason), f.price, f.filled_at)
            phase = "after" if g.held(f.symbol) == 0 else "during"
        c = CheckIn(id=uuid.uuid4().hex[:10], plan_id=plan.id if plan else None, symbol=f.symbol, phase=phase, side=f.side,
                    quantity=f.quantity, price=f.price, ts=f.filled_at, message=o.message)
        self.pending[c.id] = c
        return c

    def answer(self, check_in_id: str, a: CheckInAnswer) -> CheckIn:
        c = self.pending.pop(check_in_id)
        if c.plan_id and c.plan_id in self.gate.records:
            from app.risk.psychology import Emotions
            rec = self.gate.records[c.plan_id]
            note = " / ".join(x for x in (rec.emotions.note, a.note.strip()) if x)
            self.gate.set_emotions(c.plan_id, Emotions(**{c.phase: a.emotion}, note=note))
        return c

    def call_for(self, plan: TradePlan) -> PositionCall:
        a = self.chart(plan.symbol)
        rec = self.gate.records[plan.id]
        held = self.gate.held(plan.symbol)
        qty0 = self._entry_qty.get(plan.id, rec.quantity)
        avg = next((p.avg_price for p in self.gate.positions() if p.symbol == plan.symbol), rec.fill_price or plan.entry)
        k0 = entry_index(a.candles, rec.opened_at) if rec.opened_at else len(a.candles) - 1
        ltp = a.candles[-1].close if a.candles else avg
        return manage_position(plan, a.candles, k0, held, qty0, avg, ltp, a.external.swings, a.external.events,
                               plan.rules.trail_buffer_pct)

    def calls(self) -> list[PositionCall]:
        """One call per open position: tracked plans from the gate, plus Kite positions the gate has no plan for."""
        out, seen = [], set()
        for p in self.gate.positions():
            plan = self.gate.open_plan_for(p.symbol)
            out.append(self.call_for(plan) if plan else untracked_call(p.symbol, p.quantity, p.avg_price, p.ltp))
            seen.add(p.symbol)
        if self.account.status().connected:
            try:
                rows = [(h.symbol, h.quantity, h.average_price, h.last_price) for h in self.account.holdings()]
                rows += [(x.symbol, x.quantity, x.average_price, x.last_price) for x in self.account.positions() if x.product == "CNC"]
            except BrokerNotConnected:
                rows = []
            for sym, q, avg, ltp in rows:
                if sym not in seen and q > 0:
                    out.append(untracked_call(sym, q, avg, ltp))
                    seen.add(sym)
        return out
