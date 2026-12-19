"""Revenge trading and tilt (video 23): the first loss is the cheapest one.

* Tilt score from the seven warning signs. Detected from the record: size up after a loss, re-entry soon
  after a loss, setup quality below the checklist (grade C/D or no clear level), checklist skipped, thinking in
  rupee recovery ("make back ₹…" in the plan or journal). Ticked by hand on the journal row: physical tension,
  arguing with the chart. Two or more at once = stop trading: the risk gate refuses new buys for the day.
* Rules written while calm, enforced by the gate: two losses in a row ends the day (video 22), a cooling-off
  period after any loss, half risk after two losses in a row until a win, a one-sentence journal entry on the
  losing trade before the next buy, and personal trigger rules (trigger → break / stop for the day / half risk).
* Recovery protocol: after a bad tilt day (tilt stop or daily loss limit hit), the next session trades at half
  risk. Trades are tagged Plan or Tilt in the journal.
* Calculators: doubling down after a loss, and the video's revenge vs planned comparison in INR.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from pydantic import BaseModel, Field

from app.risk.psychology import IST, TradeRecord

SIGNS = {
    "size_up_after_loss": "Bigger size after a loss",
    "fast_reentry": "Re-entered soon after a loss",
    "low_quality_setup": "Setup below the checklist (mid-range, counter-trend, no clear level)",
    "checklist_skipped": "Pre-trade checklist skipped",
    "physical_tension": "Physical tension (jaw, heartbeat, hot face, clenched hands)",
    "arguing_with_chart": "Talking or arguing with the chart",
    "money_recovery": "Thinking in rupee recovery targets",
}
MANUAL_SIGNS = ("physical_tension", "arguing_with_chart")
TRIGGERS = ("loss", "stop_out", "big_win", "missed winner", "stopped by a few points", "outside stress")
_MONEY = re.compile(r"(₹|\brs\.?\s?\d|\brupees?\b|make (it )?back|win (it )?back|recover|back to (zero|breakeven))", re.I)


class TriggerRule(BaseModel):
    trigger: str = Field(description="loss | stop_out | big_win | a journal trigger tag (missed winner, stopped by a few points, outside stress)")
    action: str = Field("break", pattern="^(break|stop_day|half_risk)$")
    minutes: int = Field(60, ge=0, le=1440, description="For a break: how long.")


DEFAULT_RULES = [TriggerRule(trigger="stopped by a few points", action="break", minutes=60)]


def _day(t: datetime):
    return t.astimezone(IST).date()


def _closed(records: list[TradeRecord]) -> list[TradeRecord]:
    return sorted([r for r in records if r.status == "closed" and r.closed_at], key=lambda r: r.closed_at)


def loss_streak(records: list[TradeRecord]) -> int:
    n = 0
    for r in reversed(_closed(records)):
        if (r.result_r or 0) < 0:
            n += 1
        else:
            break
    return n


def money_talk(text: str | None) -> bool:
    return bool(text and _MONEY.search(text))


def candidate_signs(records: list[TradeRecord], now: datetime, p, risk_pct: float, plan) -> list[str]:
    """Signs a new buy would show, from the record and its plan (p: RiskParams)."""
    out = []
    done = _closed(records)
    last = done[-1] if done else None
    if last and (last.result_r or 0) < 0:
        if last.risk_pct and risk_pct > last.risk_pct * 1.05:
            out.append("size_up_after_loss")
        if p.reentry_minutes and now - last.closed_at < timedelta(minutes=p.reentry_minutes):
            out.append("fast_reentry")
    if (plan.setup_grade or "").upper() in ("C", "D") or (plan.setup_grade is None and plan.invalidation is None):
        out.append("low_quality_setup")
    if not plan.checklist_done:
        out.append("checklist_skipped")
    if money_talk(plan.note):
        out.append("money_recovery")
    return out


def record_signs(rec: TradeRecord) -> list[str]:
    signs = list(dict.fromkeys(rec.tilt_auto + rec.tilt_manual))
    if "money_recovery" not in signs and money_talk(rec.emotions.note):
        signs.append("money_recovery")
    return signs


class TiltStatus(BaseModel):
    tilt_signs_today: list[str]
    tilt_score: int
    blocked: bool
    reason: str
    cooldown_until: datetime | None
    journal_needed: str | None  # plan id of the losing trade that needs its sentence
    losses_in_a_row: int
    recovery_day: bool  # yesterday was a bad tilt day: half risk today
    risk_factor: float  # 1.0 normal, 0.5 = half risk
    risk_reasons: list[str]
    rules_fired: list[str]


def tilt_status(records: list[TradeRecord], now: datetime, p, rules: list[TriggerRule], tilt_days: set) -> TiltStatus:
    today = _day(now)
    todays = [r for r in records if r.opened_at and _day(r.opened_at) == today]
    signs = sorted({s for r in todays for s in record_signs(r)})
    done = _closed(records)
    last = done[-1] if done else None
    streak = loss_streak(records)
    reason, cool, need, factor, why, fired = "", None, None, 1.0, [], []
    if p.tilt_stop_signs and len(signs) >= p.tilt_stop_signs:
        reason = f"On tilt: {len(signs)} warning signs today ({', '.join(SIGNS[s].split(' (')[0].lower() for s in signs)}). Stop trading for the day (video 23)."
    if last and (last.result_r or 0) < 0:
        if p.cooldown_minutes:
            until = last.closed_at + timedelta(minutes=p.cooldown_minutes)
            if now < until:
                cool = until
                reason = reason or f"Cooling off after a loss until {until.astimezone(IST):%H:%M} IST: step away from the charts (video 23)."
        if p.journal_after_loss and len((last.emotions.note or "").strip()) < p.journal_min_chars:
            need = last.plan_id
            reason = reason or (f"Write one sentence on {last.plan_id} first: what happened and how you feel. "
                                "If you can't bring yourself to write it, don't trade (video 23).")
    if p.halve_after_losses and streak >= p.halve_after_losses:
        factor = min(factor, 0.5)
        why.append(f"{streak} losses in a row: half risk until a win")
    prev_days = sorted({_day(r.closed_at) for r in done if _day(r.closed_at) < today})
    recovery = bool(prev_days) and (prev_days[-1] in tilt_days or sum(
        r.result_r or 0 for r in done if _day(r.closed_at) == prev_days[-1]) <= -p.daily_limit_r)
    if recovery:
        factor = min(factor, p.recovery_risk_factor)
        why.append(f"recovery day after a bad day ({prev_days[-1]:%d %b}): {p.recovery_risk_factor:g}x risk")
    # personal trigger rules, on today's events
    for rule in rules:
        hits = []
        for r in [x for x in done if _day(x.closed_at) == today]:
            if (rule.trigger == "loss" and (r.result_r or 0) < 0) or (rule.trigger == "big_win" and (r.result_r or 0) >= p.big_win_r) \
                    or (rule.trigger == "stop_out" and any(e.reason == "stop" for e in r.exits)) or rule.trigger in r.triggers:
                hits.append(r)
        for r in [x for x in records if x.status == "open" and rule.trigger in x.triggers]:
            hits.append(r)
        if not hits:
            continue
        t = max((h.closed_at or now) for h in hits)
        if rule.action == "stop_day":
            fired.append(f"{rule.trigger} → stop for the day")
            reason = reason or f"Your rule: {rule.trigger} → done for the day."
        elif rule.action == "half_risk":
            fired.append(f"{rule.trigger} → half risk")
            factor = min(factor, 0.5)
            why.append(f"your rule: {rule.trigger} → half risk")
        elif rule.action == "break" and now < t + timedelta(minutes=rule.minutes):
            fired.append(f"{rule.trigger} → {rule.minutes}-minute break")
            until = t + timedelta(minutes=rule.minutes)
            cool = max(cool, until) if cool else until
            reason = reason or f"Your rule: {rule.trigger} → break until {until.astimezone(IST):%H:%M} IST."
    return TiltStatus(tilt_signs_today=signs, tilt_score=len(signs), blocked=bool(reason), reason=reason, cooldown_until=cool,
                      journal_needed=need, losses_in_a_row=streak, recovery_day=recovery, risk_factor=factor,
                      risk_reasons=why, rules_fired=fired)


# ---------- calculators ----------

class DoublingRow(BaseModel):
    loss: int
    risk_pct: float
    loss_amount: float
    total_loss: float
    drawdown_pct: float
    normal_total_loss: float  # same losses at the normal 1%


class DoublingResult(BaseModel):
    rows: list[DoublingRow]
    total_loss: float
    drawdown_pct: float
    recovery_needed_pct: float
    normal_drawdown_pct: float


def doubling_down(equity: float = 1_000_000, start_risk_pct: float = 1.0, multiplier: float = 2.0, losses: int = 4) -> DoublingResult:
    """Video: -$100, then $200, $400, $800 on $10,000 = -$1,500 (-15%), needing ~18% to recover; ~$400 at 1%."""
    rows, total, normal = [], 0.0, 0.0
    for k in range(losses):
        pct = start_risk_pct * multiplier ** k
        amt = equity * pct / 100
        total += amt
        normal += equity * start_risk_pct / 100
        rows.append(DoublingRow(loss=k + 1, risk_pct=round(pct, 3), loss_amount=round(amt, 2), total_loss=round(total, 2),
                                drawdown_pct=round(total / equity * 100, 2), normal_total_loss=round(normal, 2)))
    dd = total / equity
    return DoublingResult(rows=rows, total_loss=round(total, 2), drawdown_pct=round(dd * 100, 2),
                          recovery_needed_pct=round(dd / (1 - dd) * 100, 2) if dd < 1 else float("inf"),
                          normal_drawdown_pct=round(normal / equity * 100, 2))


class ComparisonRow(BaseModel):
    approach: str
    action: str
    entry: float
    stop: float
    target: float | None
    risk_pct: float
    shares: int
    capital: float
    trade_r: float  # in 1% R
    day_r: float  # including the first -1R stop-out
    day_rupees: float
    note: str


def revenge_vs_planned(equity: float = 1_000_000) -> list[ComparisonRow]:
    """After a first -1R stop-out (₹10,000 on ₹10 lakh). The video's prices as rupees."""
    one = equity / 100
    rev_sh = int(equity * 0.03 // (6450 - 6420))
    pl_sh = int(one // (6400 - 6320))
    rows = [
        ComparisonRow(approach="Revenge trade", action="Buys straight away mid-range at ₹6,450, no level, no sweep.", entry=6450, stop=6420,
                      target=None, risk_pct=3, shares=rev_sh, capital=rev_sh * 6450, trade_r=-3, day_r=-4, day_rupees=-4 * one,
                      note="Guessed stop at 3% risk, chopped out (the video's fill at ₹6,410 is below the stop: slippage makes it worse)."),
        ComparisonRow(approach="Planned trade, wins", action="Closes the platform for an hour, returns for a clean demand-zone sweep at ₹6,400.",
                      entry=6400, stop=6320, target=6640, risk_pct=1, shares=pl_sh, capital=pl_sh * 6400, trade_r=3, day_r=2, day_rupees=2 * one,
                      note="Normal 1% risk, 3R target."),
        ComparisonRow(approach="Planned trade, loses", action="Same plan, stopped out.", entry=6400, stop=6320, target=6640, risk_pct=1,
                      shares=pl_sh, capital=pl_sh * 6400, trade_r=-1, day_r=-2, day_rupees=-2 * one, note="Still half the revenge loss."),
    ]
    return rows
