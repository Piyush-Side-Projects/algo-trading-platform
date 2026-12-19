"""Risk gate (video 20): every order passes these checks before it reaches a broker.

It wraps any Broker (today the in-memory demo broker; later a Kite adapter) behind the same interface, so
the risk logic does not change when the real broker is plugged in. A BUY must:

  1. not come after the day / week loss limit in R was hit,
  2. execute a written trade plan (video 21): entry, structural stop, targets and management rules written
     before the order, locked once it fills (stop and target come from the plan),
  4. risk no more than 1R = risk % of current equity ((entry - stop) x quantity),
  5. need no more than the max position size (delivery: full amount, no leverage),
  6. (video 27) as a market order, not cross a spread wider than the limit when a depth feed is wired, and,
     if `thin_market_rule` is on, not go in during the open / close minutes or on an event day.

Sells that reduce or close a position always pass; an exit that is not one of the pre-written reasons is
flagged. Each filled sell is recorded in R against the risk at entry, and a fully closed plan goes into the
journal. A plan's stop can be raised, never lowered; its targets cannot move once it is open. Whether the stop sits at real structure is checked
when the trade is planned (POST /api/risk/plan), because the order alone does not carry the chart setup.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Callable

from app.broker.base import Broker
from app.core.models import Funds, Order, OrderRequest, OrderStatus, OrderType, Position, Side
from app.data.base import MarketDataProvider
from app.execution.advisor import ExecParams, gate_reason, period_at
from app.execution.orderbook import DepthProvider, NoDepth
from app.risk.management import Amendment, AmendResult, TradePlan, amend_plan, exit_check
from app.risk.psychology import IST, AmendLog, Emotions, ExitFill, GuardStatus, TradeRecord, guard_status
from app.risk.rules import LossLimits, LossStatus, RiskParams
from app.risk.tilt import DEFAULT_RULES, TiltStatus, TriggerRule, candidate_signs, tilt_status
from pydantic import BaseModel


class JournalEntry(BaseModel):
    plan_id: str
    symbol: str
    style: str
    opened_at: datetime
    closed_at: datetime
    result_r: float
    exit_reason: str
    warnings: list[str] = []


def style_of(plan: TradePlan) -> str:
    base = {"leave": "Leave it alone", "breakeven_after_bos": "Breakeven after BOS", "trail_structure": "Trail below higher lows"}[plan.rules.stop_mode]
    return base + (f", {plan.targets[0].close_pct:g}% partial" if len(plan.targets) > 1 else "")

RISK_TOLERANCE = 1.005  # rounding slack on the 1R check


class RiskGate(Broker):
    def __init__(self, inner: Broker, data: MarketDataProvider, params: RiskParams | None = None,
                 clock: Callable[[], datetime] | None = None) -> None:
        self.inner = inner
        self._data = data
        self.params = params or RiskParams()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self.limits = LossLimits()
        self._trade: dict[str, tuple[float, float]] = {}  # symbol -> (money at risk now, stop)
        self._rejected: list[Order] = []
        self.plans: dict[str, TradePlan] = {}
        self.journal: list[JournalEntry] = []
        self._open: dict[str, tuple] = {}  # symbol -> (plan id, opened, banked pnl, warnings, risk at entry)
        self.records: dict[str, TradeRecord] = {}  # plan id -> what actually happened (video 22)
        self.trigger_rules: list[TriggerRule] = [r.model_copy() for r in DEFAULT_RULES]  # personal trigger rules (video 23)
        self.tilt_days: set = set()  # IST dates on which the tilt stop fired (recovery protocol)
        self.depth: DepthProvider = NoDepth()  # order book feed (video 27); none until a broker depth feed is wired
        self.exec_params = ExecParams()
        self.frozen_version: str | None = None  # video 31: rules version the 7-stage model is currently judged on

    def model_status(self) -> dict:
        """Video 31 rollout: closed 7-stage trades on the frozen rules version, live expectancy and the risk allowed now."""
        p = self.params
        rs = [e.result_r for e in self.journal if (pl := self.plans.get(e.plan_id)) is not None and pl.entry_model == "seven_stage"
              and pl.rules_version == self.frozen_version]
        exp = round(sum(rs) / len(rs), 3) if rs else None
        need = p.backtest_expectancy_r * p.rollout_match_pct / 100
        full = (not p.live_rollout) or (len(rs) >= p.rollout_min_trades and p.backtest_expectancy_r > 0 and exp is not None and exp >= need)
        risk = p.risk_pct if full else min(p.risk_pct, p.rollout_risk_pct)
        if not p.live_rollout:
            why = "Live rollout is off: full risk."
        elif full:
            why = f"Live expectancy {exp}R over {len(rs)} trades matches the backtest ({p.backtest_expectancy_r}R): full risk."
        elif p.backtest_expectancy_r <= 0:
            why = "Set the backtest expectancy (50-setup backtest) first; until then 7-stage trades use the rollout risk."
        elif len(rs) < p.rollout_min_trades:
            why = f"{len(rs)} of {p.rollout_min_trades} live 7-stage trades so far: stay at {p.rollout_risk_pct:g}% risk."
        else:
            why = f"Live expectancy {exp}R is below {p.rollout_match_pct:g}% of the backtest's {p.backtest_expectancy_r}R: stay at {p.rollout_risk_pct:g}%."
        return {"frozen_version": self.frozen_version, "trades_on_version": len(rs), "freeze_trades": p.freeze_trades,
                "live_expectancy_r": exp, "backtest_expectancy_r": p.backtest_expectancy_r, "risk_pct_now": risk, "full_risk": full, "note": why}

    @property
    def is_live(self) -> bool:  # type: ignore[override]
        return self.inner.is_live

    def risk_status(self) -> LossStatus:
        return self.limits.status(self.clock(), self.params)

    def guard(self) -> GuardStatus:
        return guard_status(list(self.records.values()), self.clock(), self.params,
                            self.inner.funds().equity * self.params.risk_pct / 100)

    def tilt(self) -> TiltStatus:
        return tilt_status(list(self.records.values()), self.clock(), self.params, self.trigger_rules, self.tilt_days)

    def _reject(self, req: OrderRequest, reason: str) -> Order:
        if req.plan_id in self.records:
            self.records[req.plan_id].refusals.append(reason)
        o = Order(**req.model_dump(), id=f"gate-{len(self._rejected) + 1}", status=OrderStatus.REJECTED,
                  created_at=self.clock(), message=f"risk gate: {reason}")
        self._rejected.append(o)
        return o

    # ---- written plans (video 21) ----
    def create_plan(self, plan: TradePlan) -> TradePlan:
        with self._lock:
            pid = f"plan-{len(self.plans) + 1}"
            p = plan.model_copy(update={"id": pid, "symbol": plan.symbol.upper(), "status": "planned", "locked": False,
                                        "created_at": self.clock()})
            self.plans[pid] = p
            self.records[pid] = TradeRecord(plan_id=pid, symbol=p.symbol, direction=p.direction, planned_entry=p.entry,
                                            planned_stop=p.stop, planned_targets=[t.price for t in p.targets],
                                            invalidation=p.invalidation, avg_range=p.avg_range, created_at=p.created_at)
            return p

    def cancel_plan(self, plan_id: str) -> TradePlan:
        """Drop a plan that was never executed (the journal keeps it: skipping valid setups is a fear pattern)."""
        with self._lock:
            plan = self.plans[plan_id]
            if plan.status != "planned":
                raise ValueError(f"{plan_id} is {plan.status}: only a planned trade can be cancelled")
            self.plans[plan_id] = plan.model_copy(update={"status": "cancelled"})
            self.records[plan_id] = self.records[plan_id].model_copy(update={"status": "cancelled", "cancelled_at": self.clock()})
            return self.plans[plan_id]

    def set_tilt(self, plan_id: str, manual: list[str] | None, triggers: list[str] | None, tag: str | None) -> TradeRecord:
        with self._lock:
            upd = {}
            if manual is not None:
                upd["tilt_manual"] = manual
            if triggers is not None:
                upd["triggers"] = triggers
            if tag is not None:
                upd["tag"] = tag or None
            self.records[plan_id] = self.records[plan_id].model_copy(update=upd)
            return self.records[plan_id]

    def set_emotions(self, plan_id: str, e: Emotions) -> TradeRecord:
        with self._lock:
            rec = self.records[plan_id]
            merged = rec.emotions.model_copy(update={k: v for k, v in e.model_dump().items() if v not in (None, "")})
            self.records[plan_id] = rec.model_copy(update={"emotions": merged})
            return self.records[plan_id]

    def amend(self, plan_id: str, a: Amendment) -> AmendResult:
        with self._lock:
            plan = self.plans[plan_id]
            px = self._data.quote(plan.symbol).ltp if plan.status == "open" else None
            res = amend_plan(plan, a, px)
            if plan_id in self.records:
                self.records[plan_id].amendments.append(AmendLog(ts=self.clock(), stop=a.stop, targets_changed=a.targets is not None,
                                                                 bos_confirmed=a.bos_confirmed, accepted=res.accepted, errors=res.errors,
                                                                 warnings=res.warnings, while_open=plan.status == "open"))
            if res.accepted:
                self.plans[plan_id] = res.plan
                if plan.status == "open" and plan.symbol in self._trade:
                    risk, _ = self._trade[plan.symbol]
                    self._trade[plan.symbol] = (risk, res.plan.stop)
            return res

    def check(self, req: OrderRequest) -> str | None:
        """The reason a BUY would be refused, or None if it passes. Fills stop/target from the plan."""
        if req.side != Side.BUY:
            return None
        st = self.limits.status(self.clock(), self.params)
        if st.blocked:
            return st.reason
        g = self.guard()
        if g.blocked:
            return g.reason
        t = self.tilt()
        if t.blocked:
            if t.tilt_score >= self.params.tilt_stop_signs > 0:
                self.tilt_days.add(self.clock().astimezone(IST).date())
            return t.reason
        ref = req.limit_price if req.order_type == OrderType.LIMIT and req.limit_price else self._data.quote(req.symbol).ltp
        plan = self.plans.get(req.plan_id or "")
        if plan is None:
            return "write the trade plan first (entry, stop, targets, management rules) and send its plan_id"
        if plan.status != "planned" or plan.symbol != req.symbol or plan.direction != "bullish":
            return f"{plan.id} is {plan.status}, for {plan.symbol} {plan.direction}: it cannot open this buy"
        if req.symbol in self._open:
            return f"a plan is already open in {req.symbol}: manage that one"
        req.stop_price, req.target_price = plan.stop, plan.targets[0].price
        if req.stop_price is None:
            return "a structural stop is required (plan it on the Risk tab)"
        if req.stop_price >= ref:
            return f"the stop ({req.stop_price:,.2f}) must be below the entry ({ref:,.2f}) for a buy"
        if req.target_price is None or req.target_price <= ref:
            return "lock a target above the entry before the order"
        if req.order_type == OrderType.MARKET:
            now = self.clock()
            book = self.depth.depth(req.symbol, period_at(now, self.exec_params).thin)
            why = gate_reason(now, self.exec_params, book, True)
            if why:
                return why
        if self.params.location_rule and plan.range_low and plan.range_high:
            lo, hi = plan.range_low, plan.range_high
            eq = lo + (hi - lo) * self.params.equilibrium_pct / 100
            if ref > eq:
                return (f"price {ref:,.2f} is in premium ({(ref - lo) / (hi - lo) * 100:.0f}% of the range {lo:,.2f}–{hi:,.2f}): "
                        f"in an uptrend buy only in discount, below {eq:,.2f}. Wait for the pullback")
        if self.params.inducement_rule and plan.inducement_level and ref >= plan.inducement_level:
            return (f"price {ref:,.2f} is at or above the inducement ({plan.inducement_level:,.2f}): that is the bait. "
                    "No inducement sweep, no entry: wait for the sweep into your real zone and a reaction there")
        if self.params.amd_rule and plan.period_open and ref > plan.period_open:
            return (f"price {ref:,.2f} is above the period open {plan.period_open:,.2f}: with a bullish bias the best buys form "
                    "below the open, during the manipulation. Wait for the dip and the close back inside")
        if self.params.amd_rule and plan.manipulation_low and req.stop_price >= plan.manipulation_low:
            return (f"the stop {req.stop_price:,.2f} is not below the manipulation low {plan.manipulation_low:,.2f}: "
                    "put it beyond the extreme with a small buffer")
        if self.params.ote_rule and plan.ote_origin and plan.ote_extreme and plan.ote_extreme > plan.ote_origin:
            o, x = plan.ote_origin, plan.ote_extreme
            z = x - (x - o) * self.params.ote_zone_low_pct / 100
            if ref > z:
                return (f"price {ref:,.2f} is only {(x - ref) / (x - o) * 100:.0f}% into the leg {o:,.2f} → {x:,.2f}: the OTE zone starts at "
                        f"{z:,.2f} ({self.params.ote_zone_low_pct:g}%). Wait for the pullback, don't chase a shallow one")
            if req.stop_price >= o:
                return (f"the stop {req.stop_price:,.2f} is inside the leg: put it beyond the origin {o:,.2f} (the sweep low), "
                        "not at 79%, where a normal wick takes it out")
        if self.params.seven_stage_rule and plan.entry_model == "seven_stage":
            if plan.stages_passed is None:
                return "a 7-stage plan needs its stage record: check each stage on the chart and journal it (mistake 4: not journaling)"
            if plan.stages_passed < 7:
                st = plan.first_failed_stage or f"stage {plan.stages_passed + 1}"
                return f"only {plan.stages_passed} of 7 stages passed ({st} failed): each stage is a hard filter, stop here (mistake 1: skipping stages)"
            if not plan.rules_version:
                return "a 7-stage plan needs the rules version it was checked under (shown on the chart panel)"
            if self.params.freeze_trades and self.frozen_version and plan.rules_version != self.frozen_version:
                n = self.model_status()["trades_on_version"]
                if n < self.params.freeze_trades:
                    return (f"the rules changed (version {plan.rules_version}, frozen {self.frozen_version}) after only {n} trade(s): "
                            f"judge the model over {self.params.freeze_trades} trades before changing it (mistake 2)")
        if self.params.break_rule and plan.break_verdict:
            v, side = plan.break_verdict, plan.break_side
            if v == "mixed":
                return "the break is mixed (signs split between sweep and breakout): pass, it is a coin flip with a spread"
            if v == "developing":
                return "the break's follow-through is not complete yet: wait for the 1-3 candles after it, never buy the breakout candle"
            if side == "up" and v == "sweep":
                return "the high was swept (rejection): that is a reason not to buy, price is likely to fall back into the range"
            if side == "down" and v == "breakout":
                return "price was accepted below the low (a real breakdown): don't fade it by buying"
        equity = self.inner.funds().equity
        one_r = equity * self.params.risk_pct / 100
        stop_fill = req.stop_price
        if self.exec_params.size_for_slippage:  # video 27: an SL-M fills past its trigger; keep the rupee risk at 1R
            stop_fill = req.stop_price * (1 - self.exec_params.stop_slippage_pct / 100)
        risk = (ref - stop_fill) * req.quantity
        signs = candidate_signs(list(self.records.values()), self.clock(), self.params, risk / equity * 100, plan)
        allsigns = sorted(set(signs) | set(t.tilt_signs_today))
        self._pending_signs = signs
        if self.params.tilt_stop_signs and len(allsigns) >= self.params.tilt_stop_signs:
            self.tilt_days.add(self.clock().astimezone(IST).date())
            return (f"on tilt: {len(allsigns)} warning signs ({', '.join(s.replace('_', ' ') for s in allsigns)}). "
                    "Stop trading for the day (video 23)")
        if t.risk_factor < 1 and risk > one_r * t.risk_factor * RISK_TOLERANCE:
            ok = int(one_r * t.risk_factor // (ref - stop_fill))
            return (f"risk is cut to {t.risk_factor:g}x today ({'; '.join(t.risk_reasons)}): this risks {risk / one_r:.2f}R; "
                    f"size {ok:,} shares or fewer")
        mf = self.params.mitigation_risk_factor
        if plan.zone_kind == "mitigation" and mf < 1 and risk > one_r * mf * RISK_TOLERANCE:
            ok = int(one_r * mf // (ref - req.stop_price))
            return (f"a mitigation block (no sweep before the break) is lower confidence: risk at most {mf:g}R; this risks "
                    f"{risk / one_r:.2f}R. Size {ok:,} shares or fewer")
        if plan.entry_model == "seven_stage" and self.params.live_rollout:
            ms = self.model_status()
            cap_r = one_r * ms["risk_pct_now"] / self.params.risk_pct
            if risk > cap_r * RISK_TOLERANCE:
                ok = int(cap_r // (ref - stop_fill))
                return f"live rollout: 7-stage trades risk {ms['risk_pct_now']:g}% for now ({ms['note']}) This risks {risk / one_r:.2f}R; size {ok:,} shares or fewer"
        if risk > one_r * RISK_TOLERANCE:
            ok = int(one_r // (ref - stop_fill))
            return (f"risks ₹{risk:,.0f} = {risk / one_r:.2f}R, above 1R (₹{one_r:,.0f} = {self.params.risk_pct:g}% of equity); "
                    f"size {ok:,} shares or fewer")
        if g.max_risk_pct_now is not None and risk / equity * 100 > g.max_risk_pct_now * RISK_TOLERANCE:
            return (f"no sizing up after a big win: this risks {risk / equity * 100:.2f}% of equity, more than the "
                    f"{g.max_risk_pct_now:.2f}% used on the winning trade")
        cap = equity * self.params.max_position_pct / 100
        if ref * req.quantity > cap:
            return f"needs ₹{ref * req.quantity:,.0f}, above the max position size (₹{cap:,.0f}, {self.params.max_position_pct:g}% of equity)"
        if plan.entry_model == "seven_stage" and plan.rules_version:
            # Video 31: freeze the rules on the first 7-stage trade; a new version is adopted only after `freeze_trades`.
            if self.frozen_version is None or (self.frozen_version != plan.rules_version
                                               and self.model_status()["trades_on_version"] >= self.params.freeze_trades):
                self.frozen_version = plan.rules_version
        return None

    def place_order(self, req: OrderRequest) -> Order:
        with self._lock:
            reason = self.check(req)
            if reason:
                return self._reject(req, reason)
            held = {p.symbol: p for p in self.inner.positions()}
            o = self.inner.place_order(req)
            if o.status != OrderStatus.FILLED or o.filled_price is None:
                return o
            if req.side == Side.BUY:
                plan = self.plans[req.plan_id]
                self.plans[plan.id] = plan.model_copy(update={"status": "open", "locked": True})
                self._open[req.symbol] = (plan.id, self.clock(), 0.0, [], (o.filled_price - req.stop_price) * req.quantity)
                risk = (o.filled_price - req.stop_price) * req.quantity
                eq = self.inner.funds().equity
                self.records[plan.id] = self.records[plan.id].model_copy(update={
                    "status": "open", "fill_price": o.filled_price, "opened_at": self.clock(), "quantity": req.quantity,
                    "risk_pct": round(risk / eq * 100, 4) if eq else None, "tilt_auto": list(getattr(self, "_pending_signs", []))})
                old, old_stop = self._trade.get(req.symbol, (0.0, req.stop_price))
                self._trade[req.symbol] = (old + risk, max(old_stop, req.stop_price) if old else req.stop_price)
                one_r = self.inner.funds().equity * self.params.risk_pct / 100
                o.message += f"; risk ₹{risk:,.0f} = {risk / one_r:.2f}R"
            else:
                p = held.get(req.symbol)
                risk, stop = self._trade.get(req.symbol, (0.0, 0.0))
                if p and risk > 0:
                    pnl = (o.filled_price - p.avg_price) * req.quantity
                    pid, opened, banked, ws, r0 = self._open.get(req.symbol, ("", self.clock(), 0.0, [], risk))
                    r = pnl / r0  # in R of the whole position, so partial exits add up correctly
                    self.limits.record(self.clock(), r)
                    o.message += f"; result {r:+.2f}R"
                    warn = exit_check(self.plans[pid], req.exit_reason, pnl) if pid else []
                    if warn:
                        o.message += "; " + " ".join(warn)
                    left = risk - risk * req.quantity / p.quantity
                    if pid:
                        self._open[req.symbol] = (pid, opened, banked + pnl, ws + warn, r0)
                        self.records[pid].exits.append(ExitFill(ts=self.clock(), price=o.filled_price, quantity=req.quantity,
                                                                reason=req.exit_reason, r=round(r, 3)))
                    if left > 1e-9:
                        self._trade[req.symbol] = (left, stop)
                    else:
                        self._trade.pop(req.symbol, None)
                        if pid:
                            self._open.pop(req.symbol)
                            self.plans[pid] = self.plans[pid].model_copy(update={"status": "closed"})
                            self.records[pid] = self.records[pid].model_copy(update={
                                "status": "closed", "closed_at": self.clock(), "result_r": round((banked + pnl) / r0, 3)})
                            self.journal.append(JournalEntry(plan_id=pid, symbol=req.symbol, style=style_of(self.plans[pid]),
                                                             opened_at=opened, closed_at=self.clock(), result_r=round((banked + pnl) / r0, 3),
                                                             exit_reason=req.exit_reason or "unspecified", warnings=ws + warn))
            return o

    def set_stop(self, symbol: str, stop: float) -> Position:
        """Move a position's stop, only toward profit (up, for a long). The new stop is the gate's record (and the
        plan's); a live adapter would also modify the stop order at the broker."""
        if symbol in self._open:
            res = self.amend(self._open[symbol][0], Amendment(stop=stop))
            if not res.accepted:
                raise ValueError(" ".join(res.errors))
            return next(p for p in self.positions() if p.symbol == symbol)
        with self._lock:
            if symbol not in {p.symbol for p in self.inner.positions()}:
                raise KeyError(symbol)
            risk, cur = self._trade.get(symbol, (0.0, 0.0))
            if cur and stop < cur:
                raise ValueError(f"a stop moves toward profit, never away ({cur:,.2f} → {stop:,.2f} widens it)")
            if stop >= self._data.quote(symbol).ltp:
                raise ValueError("the stop must stay below the current price")
            self._trade[symbol] = (risk, stop)
        return next(p for p in self.positions() if p.symbol == symbol)

    # ---- pass-through, with risk fields added ----
    def cancel_order(self, order_id: str) -> Order:
        return self.inner.cancel_order(order_id)

    def orders(self) -> list[Order]:
        return sorted(self.inner.orders() + self._rejected, key=lambda o: o.created_at, reverse=True)

    def positions(self) -> list[Position]:
        out = []
        for p in self.inner.positions():
            risk, stop = self._trade.get(p.symbol, (0.0, None))
            out.append(p.model_copy(update={"stop": stop, "risk_amount": round(risk, 2) if risk else None,
                                            "open_r": round(p.pnl / risk, 2) if risk else None}))
        return out

    def funds(self) -> Funds:
        return self.inner.funds()

    def reset(self) -> None:
        self.inner.reset()
        self.limits = LossLimits()
        self._trade.clear()
        self._rejected.clear()
        self.plans.clear()
        self.journal.clear()
        self._open.clear()
        self.records.clear()
        self.tilt_days.clear()
