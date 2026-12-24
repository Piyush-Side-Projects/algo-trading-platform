"""Risk gate: the rules a trade has to pass, and the ledger of the trades Piyush actually made.

Trades are placed by hand on Kite; the app never sends an order. The gate does two jobs:

* `check(req)` says whether a new buy is allowed right now, and why not. The call panel shows this verdict before
  the trade. A buy must not come after the day / week loss limit in R was hit, during a cooling-off, tilt stop or
  break after losses; it must follow the call's plan (entry, structural stop, targets, management rules), risk no
  more than 1R = risk % of equity, need no more than the max position size (delivery: full amount, no leverage),
  and pass the plan's structure rules (discount entry, inducement swept, OTE zone, 7-stage record, break verdict).
* `record_trade(req, price)` books a fill seen on Kite: opens the plan, records each exit in R against the risk at
  entry, and writes a fully closed plan into the journal. A fill the gate would have refused is still booked (it
  happened), with the broken rule kept on the record, where the tilt and behaviour checks see it.

A plan's stop can be raised, never lowered; its targets cannot move once it is open.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Callable

from app.core.models import Order, OrderRequest, OrderStatus, OrderType, Position, Side
from app.data.base import MarketDataProvider
from app.execution.advisor import ExecParams, gate_reason, period_at
from app.execution.orderbook import DepthProvider, NoDepth
from app.risk.management import Amendment, AmendResult, TradePlan, amend_plan, exit_check
from app.risk.psychology import IST, AmendLog, Emotions, ExitFill, GuardStatus, TradeRecord, guard_status
from app.risk.rules import LossLimits, LossStatus, RiskParams, risk_pct_of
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
SIZED_BY_MONEY = ("strong", "notice", "multibagger")  # their stop is far away on purpose; the position itself is kept small (picks/orders.py, growth/hold.py)
BREAKOUT_TOLERANCE = 1.1  # the open can be a little above the price the shares were worked out at


class RiskGate:
    def __init__(self, data: MarketDataProvider, params: RiskParams | None = None,
                 clock: Callable[[], datetime] | None = None, equity: float | None = None) -> None:
        self.equity = equity  # Kite account value at the trade being checked or booked; None = not known
        self._data = data
        self.params = params or RiskParams()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self.limits = LossLimits()
        self._trade: dict[str, tuple[float, float]] = {}  # symbol -> (money at risk now, stop)
        self.plans: dict[str, TradePlan] = {}
        self.journal: list[JournalEntry] = []
        self._open: dict[str, tuple] = {}  # symbol -> (plan id, opened, banked pnl, warnings, risk at entry)
        self.records: dict[str, TradeRecord] = {}  # plan id -> what actually happened
        self.trigger_rules: list[TriggerRule] = [r.model_copy() for r in DEFAULT_RULES]  # personal trigger rules
        self.tilt_days: set = set()  # IST dates on which the tilt stop fired (recovery protocol)
        self.depth: DepthProvider = NoDepth()  # order book feed; none until Kite market depth is wired
        self.exec_params = ExecParams()
        self.frozen_version: str | None = None  # rules version the 7-stage model is currently judged on
        self._book: dict[str, tuple[int, float]] = {}  # symbol -> (qty, avg price) of the fills booked here

    def model_status(self) -> dict:
        """Rollout: closed 7-stage trades on the frozen rules version, live expectancy and the risk allowed now."""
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

    def risk_status(self) -> LossStatus:
        return self.limits.status(self.clock(), self.params)

    def guard(self) -> GuardStatus:
        return guard_status(list(self.records.values()), self.clock(), self.params)

    def tilt(self) -> TiltStatus:
        return tilt_status(list(self.records.values()), self.clock(), self.params, self.trigger_rules, self.tilt_days)

    # ---- plans (written from the call) ----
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

    def check(self, req: OrderRequest, booked: bool = False) -> str | None:
        """The reason a BUY would be refused, or None if it passes. Fills stop/target from the plan. Without the Kite
        account value a new buy is refused; for a fill that already happened (`booked`) only the size rules are skipped."""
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
                return "a 7-stage plan needs its stage record: check each stage on the chart and journal it"
            if plan.stages_passed < 7:
                st = plan.first_failed_stage or f"stage {plan.stages_passed + 1}"
                return f"only {plan.stages_passed} of 7 stages passed ({st} failed): each stage is a hard filter, stop here"
            if not plan.rules_version:
                return "a 7-stage plan needs the rules version it was checked under (shown on the chart panel)"
            if self.params.freeze_trades and self.frozen_version and plan.rules_version != self.frozen_version:
                n = self.model_status()["trades_on_version"]
                if n < self.params.freeze_trades:
                    return (f"the rules changed (version {plan.rules_version}, frozen {self.frozen_version}) after only {n} trade(s): "
                            f"judge the model over {self.params.freeze_trades} trades before changing it")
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
        equity = self.equity
        if not equity and not booked:
            return "the Kite balance is not known: log in to Kite, trades are sized only from the real account value"
        stop_fill = req.stop_price
        if self.exec_params.size_for_slippage:  # an SL-M fills past its trigger; keep the rupee risk at 1R
            stop_fill = req.stop_price * (1 - self.exec_params.stop_slippage_pct / 100)
        risk = (ref - stop_fill) * req.quantity
        signs = candidate_signs(list(self.records.values()), self.clock(), self.params,
                                risk / equity * 100 if equity and plan.entry_model not in SIZED_BY_MONEY else None, plan)
        allsigns = sorted(set(signs) | set(t.tilt_signs_today))
        self._pending_signs = signs
        if self.params.tilt_stop_signs and len(allsigns) >= self.params.tilt_stop_signs:
            self.tilt_days.add(self.clock().astimezone(IST).date())
            return (f"on tilt: {len(allsigns)} warning signs ({', '.join(s.replace('_', ' ') for s in allsigns)}). "
                    "Stop trading for the day")
        if equity:
            why = self._size_reason(req, plan, ref, stop_fill, risk, equity, t, g)
            if why:
                return why
        if plan.entry_model == "seven_stage" and plan.rules_version:
            # Freeze the rules on the first 7-stage trade; a new version is adopted only after `freeze_trades`.
            if self.frozen_version is None or (self.frozen_version != plan.rules_version
                                               and self.model_status()["trades_on_version"] >= self.params.freeze_trades):
                self.frozen_version = plan.rules_version
        return None

    def _size_reason(self, req: OrderRequest, plan: TradePlan, ref: float, stop_fill: float, risk: float, equity: float,
                     t: TiltStatus, g: GuardStatus) -> str | None:
        """The size rules: risk against 1R (lowered by tilt, a mitigation block or the live rollout) and the position cap."""
        cap = equity * self.params.max_position_pct / 100
        if plan.entry_model in SIZED_BY_MONEY:
            return None if ref * req.quantity <= cap else f"needs ₹{ref * req.quantity:,.0f}, above the max position size (₹{cap:,.0f}, {self.params.max_position_pct:g}% of equity)"
        one_r = equity * self.params.risk_pct / 100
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
        if plan.entry_model == "breakout":
            cap_r = equity * risk_pct_of(self.params) / 100
            planned = (ref - plan.stop) * req.quantity  # calls are sized to the stop itself, without slippage
            if planned > cap_r * BREAKOUT_TOLERANCE:
                return (f"risks ₹{planned:,.0f}, above the {risk_pct_of(self.params):g}% a trade of the live rules (₹{cap_r:,.0f}); "
                        f"size {int(cap_r // (ref - plan.stop)):,} shares or fewer")
        if risk > one_r * RISK_TOLERANCE:
            ok = int(one_r // (ref - stop_fill))
            return (f"risks ₹{risk:,.0f} = {risk / one_r:.2f}R, above 1R (₹{one_r:,.0f} = {self.params.risk_pct:g}% of equity); "
                    f"size {ok:,} shares or fewer")
        if g.max_risk_pct_now is not None and risk / equity * 100 > g.max_risk_pct_now * RISK_TOLERANCE:
            return (f"no sizing up after a big win: this risks {risk / equity * 100:.2f}% of equity, more than the "
                    f"{g.max_risk_pct_now:.2f}% used on the winning trade")
        if ref * req.quantity > cap:
            return f"needs ₹{ref * req.quantity:,.0f}, above the max position size (₹{cap:,.0f}, {self.params.max_position_pct:g}% of equity)"
        return None

    def record_trade(self, req: OrderRequest, price: float, at: datetime | None = None) -> Order:
        """Book a fill seen on Kite. A buy that breaks a gate rule is still booked, since it already happened; the
        broken rule goes on the order message and the trade record. Returns the booked fill as an Order."""
        with self._lock:
            now = at or self.clock()
            o = Order(**req.model_dump(), id=f"fill-{sum(len(r.exits) + 1 for r in self.records.values()) + 1}",
                      status=OrderStatus.FILLED, created_at=now, filled_price=round(price, 2), filled_at=now)
            plan = self.plans.get(req.plan_id or "") if req.side == Side.BUY else None
            if req.side == Side.BUY and plan is not None:
                req.stop_price, req.target_price = plan.stop, plan.targets[0].price
                o.stop_price, o.target_price = req.stop_price, req.target_price
            reason = self.check(req.model_copy(update={"order_type": OrderType.LIMIT, "limit_price": price}), booked=True) if plan else None
            qty, avg = self._book.get(req.symbol, (0, 0.0))
            if req.side == Side.BUY:
                self._book[req.symbol] = (qty + req.quantity, (avg * qty + price * req.quantity) / (qty + req.quantity))
                if plan is None:
                    o.message = "no call for this trade: not tracked in R"
                    return o
                if reason:
                    self.records[plan.id].refusals.append(reason)
                    o.message = f"taken against the gate: {reason}"
                self._open_plan(plan, req, price, now)
                risk = (price - plan.stop) * req.quantity
                in_r = f" = {risk / (self.equity * self.params.risk_pct / 100):.2f}R" if self.equity else ""
                o.message = "; ".join(x for x in (o.message, f"risk ₹{risk:,.0f}{in_r}") if x)
                return o
            # sell: only what is held here counts (shares bought before the app are not in the ledger)
            n = min(req.quantity, qty)
            if n <= 0:
                o.message = "no tracked position: not booked in R"
                return o
            pnl = (price - avg) * n
            self._book[req.symbol] = (qty - n, avg) if qty > n else None  # type: ignore[assignment]
            if self._book[req.symbol] is None:
                self._book.pop(req.symbol)
            risk, stop = self._trade.get(req.symbol, (0.0, 0.0))
            if risk > 0:
                o.message = self._book_exit(req, price, n, qty, pnl, risk, stop, now)
            return o

    def _open_plan(self, plan: TradePlan, req: OrderRequest, price: float, now: datetime) -> None:
        risk = (price - plan.stop) * req.quantity
        if req.symbol in self._open:  # adding to an open trade: same plan, more risk
            pid, opened, banked, ws, r0 = self._open[req.symbol]
            self._open[req.symbol] = (pid, opened, banked, ws, r0 + risk)
        else:
            self.plans[plan.id] = plan.model_copy(update={"status": "open", "locked": True})
            self._open[req.symbol] = (plan.id, now, 0.0, [], risk)
            eq = self.equity
            self.records[plan.id] = self.records[plan.id].model_copy(update={
                "status": "open", "fill_price": price, "opened_at": now, "quantity": req.quantity,
                "risk_pct": round(risk / eq * 100, 4) if eq else None, "tilt_auto": list(getattr(self, "_pending_signs", []))})
        old, old_stop = self._trade.get(req.symbol, (0.0, plan.stop))
        self._trade[req.symbol] = (old + risk, max(old_stop, plan.stop) if old else plan.stop)

    def _book_exit(self, req: OrderRequest, price: float, n: int, held: int, pnl: float, risk: float, stop: float, now: datetime) -> str:
        pid, opened, banked, ws, r0 = self._open.get(req.symbol, ("", now, 0.0, [], risk))
        r = pnl / r0  # in R of the whole position, so partial exits add up correctly
        self.limits.record(now, r)
        msg = f"result {r:+.2f}R"
        warn = exit_check(self.plans[pid], req.exit_reason, pnl) if pid else []
        if warn:
            msg += "; " + " ".join(warn)
        left = risk - risk * n / held
        if pid:
            self._open[req.symbol] = (pid, opened, banked + pnl, ws + warn, r0)
            self.records[pid].exits.append(ExitFill(ts=now, price=price, quantity=n, reason=req.exit_reason, r=round(r, 3)))
        if left > 1e-9:
            self._trade[req.symbol] = (left, stop)
        else:
            self._trade.pop(req.symbol, None)
            if pid:
                self._open.pop(req.symbol)
                total = round((banked + pnl) / r0, 3)
                self.plans[pid] = self.plans[pid].model_copy(update={"status": "closed"})
                self.records[pid] = self.records[pid].model_copy(update={"status": "closed", "closed_at": now, "result_r": total})
                self.journal.append(JournalEntry(plan_id=pid, symbol=req.symbol, style=style_of(self.plans[pid]), opened_at=opened,
                                                 closed_at=now, result_r=total, exit_reason=req.exit_reason or "unspecified",
                                                 warnings=ws + warn))
        return msg

    def adopt(self, plan: TradePlan, quantity: int, price: float, kite_avg: float, at: datetime | None = None) -> TradePlan:
        """Take over a holding bought before the app: book it at `price` (that day's close) under `plan`, without
        the entry rules (it is not a new trade) and without counting it as one today. Results in R and rupees are
        measured from the adoption price; Kite's own average stays on the record."""
        p = self.create_plan(plan)
        with self._lock:
            now = at or self.clock()
            self._book[p.symbol] = (quantity, price)
            self._open_plan(p, OrderRequest(symbol=p.symbol, side=Side.BUY, quantity=quantity, plan_id=p.id), price, now)
            self.records[p.id] = self.records[p.id].model_copy(update={"adopted": True, "kite_avg_price": round(kite_avg, 2)})
            return self.plans[p.id]

    def open_plan_for(self, symbol: str) -> TradePlan | None:
        pid = self._open.get(symbol, ("",))[0]
        return self.plans.get(pid) if pid else None

    def held(self, symbol: str) -> int:
        return self._book.get(symbol, (0, 0.0))[0]

    # ---- ledger of the booked fills ----
    def _ltp(self, sym: str, fallback: float) -> float:
        try:
            return self._data.quote(sym).ltp
        except ValueError:  # no candles stored for it (e.g. a stock outside the scan universe)
            return fallback

    def positions(self) -> list[Position]:
        out = []
        for sym, (qty, avg) in self._book.items():
            ltp = self._ltp(sym, avg)
            risk, stop = self._trade.get(sym, (0.0, None))
            pnl = round((ltp - avg) * qty, 2)
            out.append(Position(symbol=sym, quantity=qty, avg_price=round(avg, 2), ltp=ltp, pnl=pnl, stop=stop,
                                risk_amount=round(risk, 2) if risk else None, open_r=round(pnl / risk, 2) if risk else None))
        return out

    def reset(self) -> None:
        """Clear every plan, fill and result (tests, and a fresh start)."""
        self.__init__(self._data, self.params, self.clock)
