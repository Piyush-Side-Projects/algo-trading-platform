"""Trade desk: watches the Kite account for new fills, books them through the risk gate, asks for the feelings
check-in, and gives the management call for every open position.

Kite is read-only here. A new BUY fill is matched to the call it follows (picks/exits.py, or calls/breakout.py for one from before),
which becomes the trade's plan; a buy without one is booked without a plan. A SELL fill is booked as an exit, with the reason taken from the
management call it followed (or none, which the journal flags).

A stock on the Multibagger list (app/growth) is held for the long run: its trades get the slower plan of growth/hold.py. That goes
after a call of the live setup, but before one of the breakout rules.

Trades opened on the old 7-step calls keep the plan they were bought with (calls/manage.py). Holdings bought before the app are adopted on the first sync that sees them: booked at that day's price, with a
stop below the latest swing low and the next swing highs as targets, and managed like any other trade from then on.

With a store (DynamoDB on AWS), every change is saved as an event under pk DESK and replayed on start, so trades,
plans, feelings and gate settings survive restarts and are shared by the API and the 5-minute market job. Events
are applied in sort-key order on every read, so two Lambda instances end up with the same state.
"""
from __future__ import annotations

import threading
import uuid
from datetime import date, datetime, timezone
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from app.analysis.pipeline import AnalysisResult
from app.broker.base import BrokerAccount, BrokerNotConnected, Fill, account_value
from app.calls import breakout
from app.calls.manage import PositionCall, entry_index, manage_position, untracked_call
from app.cloud.store import Store, sort_key
from app.core.models import Candle, OrderRequest, Side
from app.growth import hold
from app.market_calendar import OPEN
from app.picks import exits
from app.risk.gate import RiskGate
from app.risk.management import ManagementRules, TargetLeg, TradePlan
from app.risk.rules import RiskParams

Phase = Literal["before", "during", "after"]
PARTIAL_PCT = 50
DESK = "DESK"
ADOPT_STOP_BUFFER_PCT = 0.05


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
    check_ins: list[CheckIn] = []  # every check-in still waiting for an answer
    booked: list[CheckIn] = []  # check-ins of the fills booked by this sync
    adopted: list[str] = []  # holdings taken over by this sync
    closed_outside: list[str] = []  # tracked positions no longer on Kite (sold on a day the app did not see)


def plan_for_holding(symbol: str, a: AnalysisResult, price: float) -> TradePlan | None:
    """The plan for adopting a holding at `price`: stop just below the latest swing low under the price, T1 at the
    nearest swing high above it (half off) and the final target at the next one. Without a swing high above, the
    final target is 2R. None when the chart has no swing low below the price to put a stop under."""
    swings = a.external.swings
    lows = [s for s in swings if s.kind == "low" and s.price < price]
    if not lows:
        return None
    stop = round(max(lows, key=lambda s: s.index).price * (1 - ADOPT_STOP_BUFFER_PCT / 100), 2)
    if stop >= price:
        return None
    highs = sorted({round(s.price, 2) for s in swings if s.kind == "high" and s.price > price})
    if len(highs) >= 2:
        legs = [TargetLeg(price=highs[0], close_pct=PARTIAL_PCT, label="T1"), TargetLeg(price=highs[1], close_pct=100, label="final target")]
    elif highs:
        legs = [TargetLeg(price=highs[0], close_pct=100, label="final target")]
    else:
        legs = [TargetLeg(price=round(price + 2 * (price - stop), 2), close_pct=100, label="2R (no swing high above)")]
    return TradePlan(symbol=symbol, direction="bullish", entry=round(price, 2), stop=stop, targets=legs,
                     rules=ManagementRules(timeframe=a.interval, stop_mode="trail_structure"), checklist_done=True)


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _dt(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


class TradeDesk:
    def __init__(self, account: BrokerAccount, gate: RiskGate, chart: Callable[[str], AnalysisResult],
                 store: Store | None = None, against: Callable[[str], dict[str, int]] | None = None,
                 growth: Callable[[], dict[str, str]] | None = None, history: Callable[[str], list[Candle]] | None = None,
                 half_year: Callable[[str], float | None] | None = None, split: Callable[[str, date], float] | None = None) -> None:
        """growth() -> symbol -> stage of the Multibagger list. history(symbol) -> its Daily candles, longer than the chart's.
        half_year(symbol) -> growth of its yearly profit over the last 6 months (picks/profits.py).
        split(symbol, day) -> what splits and bonuses since then multiply its price by (data/splits.py).
        against(symbol) -> evening -> how the stock did next to the Nifty 50 and its sector (breakout.read_market)."""
        self.account, self.gate, self.chart, self.store = account, gate, chart, store
        self.against = against or (lambda _: {})
        self.growth = growth or dict
        self.half_year = half_year or (lambda _: None)
        self.split = split or (lambda *_: 1.0)
        self.history = history or (lambda s: self.chart(s).candles)
        self._params0 = gate.params.model_copy()
        self._lock = threading.RLock()
        self._seen: set[str] = set()
        self._entry_qty: dict[str, int] = {}  # plan id -> shares bought
        self.pending: dict[str, CheckIn] = {}
        self._applied: list[str] = []  # sort keys of the stored events applied so far, in order
        self.refresh()

    # ---------- stored events ----------
    def _reset(self) -> None:
        self.gate.reset()
        self.gate.params = self._params0.model_copy()
        self._seen, self._entry_qty, self.pending, self._applied = set(), {}, {}, []

    def refresh(self) -> None:
        """Apply events other processes saved since the last read. If one sorts before an event already applied,
        rebuild from the start so every process applies them in the same order."""
        if self.store is None:
            return
        with self._lock:
            events = self.store.query(DESK)
            done = set(self._applied)
            new = [e for e in events if e["sk"] not in done]
            if not new:
                return
            if self._applied and new[0]["sk"] < self._applied[-1]:
                self._reset()
                new = events
            for e in new:
                self._apply(e)
                self._applied.append(e["sk"])

    def _emit(self, kind: str, **data: Any) -> dict:
        """Save an event (when there is a store) and apply it here."""
        e = {"pk": DESK, "sk": f"{sort_key()}#{kind}", "kind": kind, **data}
        if self.store is not None:
            self.refresh()
            self.store.put(e)
            self._applied.append(e["sk"])
        self._apply(e)
        return e

    def _at(self, e: dict) -> datetime:
        return _dt(e.get("at")) or datetime.now(timezone.utc)

    def _apply(self, e: dict) -> None:
        g, kind = self.gate, e["kind"]
        clock = g.clock
        g.clock = (lambda t=self._at(e): t)  # gate rules read the time of the event, also on replay
        if kind in ("fill", "adopt"):  # events saved before the value was read from Kite have none: risk % unknown
            g.equity = float(e["equity"]) if e.get("equity") else None
        try:
            if kind == "fill":
                self._apply_fill(e)
            elif kind == "adopt":
                p = g.adopt(TradePlan(**e["plan"]), int(e["quantity"]), float(e["price"]), float(e["kite_avg"]), self._at(e))
                self._entry_qty[p.id] = int(e["quantity"])
            elif kind == "closed_outside":
                g.record_trade(OrderRequest(symbol=e["symbol"], side=Side.SELL, quantity=int(e["quantity"]), exit_reason="closed_outside"),
                               float(e["price"]), self._at(e))
            elif kind == "answer":
                self._apply_answer(e["check_in_id"], CheckInAnswer(emotion=e["emotion"], note=e.get("note") or ""))
            elif kind == "params":
                g.params = RiskParams(**e["params"])
        finally:
            g.clock = clock

    # ---------- sync with Kite ----------
    def sync(self) -> SyncResult:
        self.refresh()
        st = self.account.status()
        if not st.connected:
            return SyncResult(connected=False, message=st.message, check_ins=list(self.pending.values()))
        try:
            fills = self.account.trades()
            holdings = self.account.holdings()
            positions = self.account.positions()
            value = account_value(self.account.funds(), holdings, positions)
        except BrokerNotConnected as e:
            return SyncResult(connected=False, message=str(e), check_ins=list(self.pending.values()))
        booked: list[CheckIn] = []
        with self._lock:
            adopted = self._adopt(holdings, value)
            for f in sorted(fills, key=lambda x: (x.filled_at or datetime.min.replace(tzinfo=timezone.utc), x.trade_id)):
                if f.trade_id in self._seen:
                    continue
                if self.store is not None and not self.store.once(f"deskfill#{f.trade_id}", days=400):
                    self.refresh()  # another process booked it; pick up its event
                    continue
                booked.append(self.book(f, value))
            gone = self._closed_outside(holdings, positions, fills)
        return SyncResult(connected=True, message=st.message, new_fills=len(booked), check_ins=list(self.pending.values()),
                          booked=booked, adopted=adopted, closed_outside=gone)

    def _adopt(self, holdings: list, value: float | None = None) -> list[str]:
        """Take over holdings the ledger does not have yet (bought before the app, or on a day it did not see)."""
        out = []
        for h in holdings:
            qty = h.quantity - getattr(h, "sold_today", 0)
            if qty <= 0 or self.gate.held(h.symbol) > 0:
                continue
            stage = self.growth().get(h.symbol)
            if (missed := self._missed_buy(h.symbol, qty, h.average_price, stage)):
                if self.store.once(f"deskfill#{missed.trade_id}", days=400):
                    self.book(missed, value)
                else:
                    self.refresh()
                continue
            try:
                a = self.chart(h.symbol)
            except ValueError:  # no candles stored for it yet
                continue
            price = a.candles[-1].close if a.candles else h.last_price
            plan = hold.plan_for(h.symbol, price) if stage else plan_for_holding(h.symbol, a, price)
            if plan is None:
                continue  # no swing low to set a stop under: shown as a position without a plan
            day = datetime.now(timezone.utc).date().isoformat()
            if self.store is not None and not self.store.once(f"adopt#{h.symbol}#{day}", days=30):
                self.refresh()
                continue
            self._emit("adopt", symbol=h.symbol, quantity=qty, price=round(price, 2), kite_avg=h.average_price,
                       plan=plan.model_dump(mode="json"), equity=value, at=datetime.now(timezone.utc).isoformat())
            out.append(h.symbol)
        return out

    def _missed_buy(self, symbol: str, quantity: int, avg_price: float, stage: str | None) -> Fill | None:
        """A holding bought on a call on a day the app did not read Kite. It gets that call's stop-loss and way to sell, not the plan
        made up for a holding from before the app."""
        today = datetime.now(timezone.utc).astimezone(breakout.IST).date()
        for c in self.store.calls(limit=300) if self.store else []:
            if c.get("symbol") != symbol or c.get("model") not in (*exits.MODELS, breakout.MODEL):
                continue
            if c["model"] == breakout.MODEL and stage == "watching":
                continue
            day = breakout.next_session(date.fromisoformat(c["as_of"]))
            low, high = (c["buy"]["stop"], c["buy"].get("highest", c["buy"]["final"])) if c["model"] == breakout.MODEL else (c["stop"], c["entry"] * 1.1)
            if day < today and low < avg_price <= high:
                return Fill(trade_id=f"missed-{symbol}-{day}", order_id="", symbol=symbol, side=Side.BUY, quantity=quantity, price=avg_price,
                            filled_at=datetime.combine(day, OPEN, breakout.IST))
        return None

    def _passes(self, symbol: str) -> bool:
        """On Universe or Radar tonight: a buy he makes before the call is sold like the others of the setup."""
        return self.store is not None and any(r["symbol"] == symbol and r.get("pick") for r in self.store.latest_scan()[1])

    def _closed_outside(self, holdings: list, positions: list, fills: list[Fill]) -> list[str]:
        """A tracked position that is on neither the holdings nor today's positions was sold on a day the app did
        not read: book it out at the last price so the ledger matches Kite."""
        on_kite = {h.symbol for h in holdings if h.quantity - getattr(h, "sold_today", 0) > 0}
        on_kite |= {p.symbol for p in positions if p.quantity > 0}
        on_kite |= {f.symbol for f in fills if f.side == Side.BUY}
        out = []
        for p in self.gate.positions():
            if p.symbol in on_kite:
                continue
            self._emit("closed_outside", symbol=p.symbol, quantity=p.quantity, price=p.ltp, at=datetime.now(timezone.utc).isoformat())
            out.append(p.symbol)
        return out

    def book(self, f: Fill, value: float | None = None) -> CheckIn:
        """Book one fill through the gate and queue its check-in. `value` is the Kite account value at that moment,
        saved with the event because the trade's risk % is measured against it. Everything that depends on the chart (the plan of
        a new buy, the exit reason of a sell) is worked out here and saved with the event, so a replay gives the
        same result without reading the chart again."""
        new_plan = None
        reason = None
        if f.side == Side.BUY:
            if self.gate.open_plan_for(f.symbol) is None:
                day = (f.filled_at or datetime.now(timezone.utc)).astimezone(breakout.IST).date()
                calls = self.store.calls(limit=300) if self.store else []
                if pick := exits.call_for_buy(calls, f.symbol, day):
                    p = exits.plan_for(f.symbol, f.price, pick["model"])
                else:
                    call, stage = breakout.call_for_buy(calls, f.symbol, day), self.growth().get(f.symbol)
                    slow = stage == "watching" or stage and call is None
                    p = hold.plan_for(f.symbol, f.price) if slow else breakout.plan_of(f.symbol, call) if call else None
                    if p is None and self._passes(f.symbol):
                        p = exits.plan_for(f.symbol, f.price)
                new_plan = p.model_dump(mode="json") if p else None
        else:
            plan = self.gate.open_plan_for(f.symbol)
            if plan:
                try:
                    call = self.call_for(plan)
                    reason = call.exit_reason if call.action in ("exit", "book_partial") else None
                except ValueError:
                    reason = None
        e = self._emit("fill", fill=f.model_dump(mode="json"), new_plan=new_plan, exit_reason=reason, check_in_id=uuid.uuid4().hex[:10],
                       equity=value, at=_iso(f.filled_at) or datetime.now(timezone.utc).isoformat())
        return self.pending[e["check_in_id"]]

    def _apply_fill(self, e: dict) -> None:
        g, f = self.gate, Fill(**e["fill"])
        self._seen.add(f.trade_id)
        at = f.filled_at or self._at(e)
        if f.side == Side.BUY:
            plan = g.open_plan_for(f.symbol)
            phase: Phase = "before"
            if plan is None and e.get("new_plan"):
                plan = g.create_plan(TradePlan(**e["new_plan"]))
            o = g.record_trade(OrderRequest(symbol=f.symbol, side=Side.BUY, quantity=f.quantity, plan_id=plan.id if plan else None), f.price, at)
            if plan:
                self._entry_qty[plan.id] = self._entry_qty.get(plan.id, 0) + f.quantity
        else:
            plan = g.open_plan_for(f.symbol)
            o = g.record_trade(OrderRequest(symbol=f.symbol, side=Side.SELL, quantity=f.quantity, exit_reason=e.get("exit_reason")), f.price, at)
            phase = "after" if g.held(f.symbol) == 0 else "during"
        c = CheckIn(id=e["check_in_id"], plan_id=plan.id if plan else None, symbol=f.symbol, phase=phase, side=f.side,
                    quantity=f.quantity, price=f.price, ts=f.filled_at, message=o.message)
        self.pending[c.id] = c

    # ---------- check-ins and settings ----------
    def answer(self, check_in_id: str, a: CheckInAnswer) -> CheckIn:
        self.refresh()
        c = self.pending[check_in_id]
        self._emit("answer", check_in_id=check_in_id, emotion=a.emotion, note=a.note)
        return c

    def _apply_answer(self, check_in_id: str, a: CheckInAnswer) -> None:
        c = self.pending.pop(check_in_id, None)
        if c and c.plan_id and c.plan_id in self.gate.records:
            from app.risk.psychology import Emotions
            rec = self.gate.records[c.plan_id]
            note = " / ".join(x for x in (rec.emotions.note, a.note.strip()) if x)
            self.gate.set_emotions(c.plan_id, Emotions(**{**rec.emotions.model_dump(), c.phase: a.emotion, "note": note}))

    def set_params(self, p: RiskParams) -> RiskParams:
        self._emit("params", params=p.model_dump(mode="json"), at=datetime.now(timezone.utc).isoformat())
        return self.gate.params

    # ---------- management calls ----------
    def evening_calls(self) -> list[PositionCall]:
        """The calls decided on the day's close, all but those of the oldest trades: the evening job's sell alerts."""
        self.refresh()
        out = []
        for p in self.gate.positions():
            plan = self.gate.open_plan_for(p.symbol)
            if plan and (plan.entry_model in (*exits.MODELS, breakout.MODEL) or self._slow(plan)):
                try:
                    out.append(self.call_for(plan))
                except ValueError:  # no chart data for it
                    continue
        return out

    def _slow(self, plan: TradePlan) -> bool:
        """Sold by growth/hold.py: bought as a multibagger, or an older trade in a stock he is now watching on that list."""
        return plan.entry_model == hold.MODEL or plan.entry_model not in (*exits.MODELS, breakout.MODEL) and self.growth().get(plan.symbol) == "watching"

    def call_for(self, plan: TradePlan) -> PositionCall:
        a = self.chart(plan.symbol)
        rec = self.gate.records[plan.id]
        held = self.gate.held(plan.symbol)
        qty0 = self._entry_qty.get(plan.id, rec.quantity)
        avg = next((p.avg_price for p in self.gate.positions() if p.symbol == plan.symbol), rec.fill_price or plan.entry)
        k0 = entry_index(a.candles, rec.opened_at) if rec.opened_at else len(a.candles) - 1
        ltp = a.candles[-1].close if a.candles else avg
        opened = (rec.opened_at or datetime.now(timezone.utc)).astimezone(breakout.IST).date()
        if plan.entry_model in exits.MODELS:
            return exits.manage(plan, self.history(plan.symbol), opened, held, qty0, avg, ltp, self.half_year(plan.symbol), self.split(plan.symbol, opened))
        if self._slow(plan):
            call = hold.manage(plan, self.history(plan.symbol), opened, held, qty0, avg, ltp)
            return call.model_copy(update={"adopted": True, "kite_avg_price": rec.kite_avg_price}) if rec.adopted else call
        if plan.entry_model == breakout.MODEL:
            return breakout.manage(plan, a.candles, opened, held, qty0, avg, ltp, self.against(plan.symbol))
        call = manage_position(plan, a.candles, k0, held, qty0, avg, ltp, a.external.swings, a.external.events,
                               plan.rules.trail_buffer_pct)
        if rec.adopted:
            call = call.model_copy(update={"adopted": True, "kite_avg_price": rec.kite_avg_price})
        return call

    def calls(self) -> list[PositionCall]:
        """One call per open position: tracked plans from the gate, plus Kite positions the gate has no plan for."""
        self.refresh()
        out, seen = [], set()
        for p in self.gate.positions():
            plan = self.gate.open_plan_for(p.symbol)
            try:
                out.append(self.call_for(plan) if plan else untracked_call(p.symbol, p.quantity, p.avg_price, p.ltp))
            except ValueError:  # no chart data for it
                out.append(untracked_call(p.symbol, p.quantity, p.avg_price, p.ltp))
            seen.add(p.symbol)
        if self.account.status().connected:
            try:
                rows = [(h.symbol, h.quantity - h.sold_today, h.average_price, h.last_price) for h in self.account.holdings()]
                rows += [(x.symbol, x.quantity, x.average_price, x.last_price) for x in self.account.positions() if x.product == "CNC"]
            except BrokerNotConnected:
                rows = []
            for sym, q, avg, ltp in rows:
                if sym not in seen and q > 0:
                    out.append(untracked_call(sym, q, avg, ltp))
                    seen.add(sym)
        return out
