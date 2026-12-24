"""Risk management: size from the stop, measure in R, cap the losses.

* Position size = risk amount / stop distance. Risk amount = a fixed % of current equity (default 1%, 0.5-2%).
  NSE cash delivery: whole shares, full amount paid (no leverage), so size is rounded DOWN and capped by
  available cash and a max position size; rounding and caps can only lower the risk, never raise it.
* R = one unit of risk. 1R is recomputed from current equity after every result, so risk shrinks in a
  drawdown and grows with the account.
* The stop comes from structure (the level that proves the idea wrong, beyond the liquidity sweep, plus a
  buffer), never from a money amount. A stop inside structure, a stop far past it (a fixed distance), a stop
  too tight for normal noise and a widened stop are flagged or rejected.
* Day / week loss limits in R (the risk gate, app/risk/gate.py, blocks new buys once one is hit).
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field


IST = timezone(timedelta(hours=5, minutes=30))


class RiskParams(BaseModel):
    risk_pct: float = Field(1.0, ge=0.5, le=2.0, description="% of current equity risked per trade (1R). Typical: 0.5-2%, 1% baseline.")
    max_position_pct: float = Field(50, ge=1, le=100, description="Largest position as % of equity (delivery: full amount paid, no leverage).")
    stop_buffer_pct: float = Field(0.05, ge=0, le=2, description="Buffer beyond the structural level / sweep wick, as % of price.")
    far_beyond_ranges: float = Field(1.0, ge=0.1, le=10, description="A stop more than this many average ranges past structure looks like a fixed distance.")
    min_stop_ranges: float = Field(0.5, ge=0, le=5, description="A stop closer than this many average ranges to entry is inside normal noise.")
    daily_limit_r: float = Field(3.0, ge=0.5, le=20, description="Stop for the day once realised losses reach this many R.")
    weekly_limit_r: float = Field(6.0, ge=1, le=50, description="Stop for the week once realised losses reach this many R.")
    pause_after_losses: int = Field(2, ge=0, le=10, description="Step away for the rest of the day after this many losses in a row (0 = off).")
    big_win_r: float = Field(2.0, ge=0.5, le=20, description="A closed trade at or above this many R counts as a big win.")
    after_big_win: int = Field(1, ge=0, le=2, description="After a big win today: 0 = nothing, 1 = no sizing up (risk % capped at that trade's), 2 = stop for the day.")
    cooldown_minutes: int = Field(60, ge=0, le=1440, description="Cooling-off after any losing trade: no new buys for this many minutes (0 = off).")
    reentry_minutes: int = Field(120, ge=0, le=2880, description="Tilt sign: a new trade within this many minutes of a loss counts as a fast re-entry.")
    halve_after_losses: int = Field(2, ge=0, le=10, description="Half risk after this many losses in a row (any days), back to full after a win (0 = off).")
    journal_after_loss: int = Field(1, ge=0, le=1, description="1 = the losing trade needs a journal sentence before the next buy.")
    journal_min_chars: int = Field(15, ge=1, le=500, description="Shortest journal sentence that counts.")
    tilt_stop_signs: int = Field(2, ge=0, le=7, description="Stop for the day at this many tilt warning signs at once (0 = off).")
    recovery_risk_factor: float = Field(0.5, ge=0.1, le=1, description="Risk multiplier for the session after a bad tilt day (tilt stop or daily loss limit).")
    max_new_trades_day: int = Field(3, ge=0, le=50, description="Most new trades a day (0 = off): overtrading guard. Swing default 3.")
    location_rule: int = Field(1, ge=0, le=1, description="1 = refuse a buy above the plan's range equilibrium (premium). Needs the range on the plan.")
    equilibrium_pct: float = Field(50, ge=30, le=70, description="Equilibrium as % of the plan's range (typical: 50).")
    seven_stage_rule: int = Field(1, ge=0, le=1, description="1 = a plan labelled 7-stage model needs all 7 stages passed and a rules version.")
    freeze_trades: int = Field(50, ge=0, le=500, description="trades on one rules version before a changed version is accepted (0 = off). No tweaking after 3 losses.")
    live_rollout: int = Field(1, ge=0, le=1, description="1 = 7-stage trades start at the rollout risk until live results match the backtest.")
    rollout_risk_pct: float = Field(0.5, ge=0.1, le=2, description="risk % per 7-stage trade during the live rollout.")
    rollout_min_trades: int = Field(20, ge=1, le=500, description="live 7-stage trades needed before scaling up to full risk.")
    backtest_expectancy_r: float = Field(0.0, ge=0, le=10, description="expectancy (R per trade) of the 50-setup backtest. 0 = not set: stay at rollout risk.")
    rollout_match_pct: float = Field(80, ge=10, le=200, description="live expectancy must reach this % of the backtest's to scale up.")
    ote_rule: int = Field(1, ge=0, le=1, description="1 = with the plan's OTE leg, refuse a buy above its 62% level (chasing) or a stop not below the leg's origin.")
    ote_zone_low_pct: float = Field(62, ge=38, le=90, description="start of the OTE zone used by the gate (% retracement of the leg).")
    amd_rule: int = Field(1, ge=0, le=1, description="1 = refuse a buy above the plan's period open (weekly / daily open), or with the stop not below its manipulation low.")
    break_rule: int = Field(1, ge=0, le=1, description="1 = refuse a buy whose key-level break is mixed or still developing, or that fades a real break (buying a swept high / a real breakdown).")
    mitigation_risk_factor: float = Field(0.5, ge=0.1, le=1, description="most risk on a mitigation-block plan, as a share of 1R (lower confidence).")
    inducement_rule: int = Field(1, ge=0, le=1, description="1 = refuse a buy at or above the plan's inducement level (not swept into the real zone yet).")


def risk_pct_of(p: RiskParams) -> float:
    """% of the account a trade risks now, in the test and in live calls: the rollout risk while the rollout is on."""
    return min(p.risk_pct, p.rollout_risk_pct) if p.live_rollout else p.risk_pct


# ---------- position size ----------

class SizeResult(BaseModel):
    equity: float
    risk_pct: float
    risk_amount: float  # 1R in money
    stop_distance: float
    exact_size: float  # risk amount / stop distance, before rounding
    shares: int  # final: whole shares, rounded down, after cash and size caps
    shares_by_risk: int  # whole shares from the formula alone
    capital_required: float
    position_pct: float
    actual_risk: float  # money lost if stopped with the final size
    actual_risk_r: float
    capped_by: str | None = None  # "available cash" | "max position size"
    warnings: list[str] = []


def size_position(equity: float, entry: float, stop: float, p: RiskParams = RiskParams(),
                  available_cash: float | None = None, lot_size: int = 1) -> SizeResult:
    risk_amount = equity * p.risk_pct / 100
    dist = abs(entry - stop)
    warnings: list[str] = []
    exact = risk_amount / dist if dist > 0 else 0.0
    by_risk = int(math.floor(exact / lot_size + 1e-9)) * lot_size
    shares, capped = by_risk, None
    cash = equity if available_cash is None else available_cash
    limits = [("available cash", cash), ("max position size", equity * p.max_position_pct / 100)]
    for name, money in limits:
        fit = int(math.floor(money / entry / lot_size + 1e-9)) * lot_size if entry > 0 else 0
        if fit < shares:
            warnings.append(f"{by_risk:,} shares need ₹{by_risk * entry:,.0f}, more than the {name} (₹{money:,.0f}); "
                            f"cut to {fit:,} shares, so the trade risks less than 1R.")
            shares, capped = fit, name
    if dist <= 0:
        warnings.append("Stop equals entry: no stop distance, no size.")
    elif by_risk == 0:
        warnings.append("Risk amount is smaller than one share's stop distance: the trade is too big for this account at this risk.")
    actual = shares * dist
    return SizeResult(equity=round(equity, 2), risk_pct=p.risk_pct, risk_amount=round(risk_amount, 2), stop_distance=round(dist, 4),
                      exact_size=round(exact, 4), shares=shares, shares_by_risk=by_risk, capital_required=round(shares * entry, 2),
                      position_pct=round(shares * entry / equity * 100, 2) if equity else 0.0, actual_risk=round(actual, 2),
                      actual_risk_r=round(actual / risk_amount, 3) if risk_amount else 0.0, capped_by=capped, warnings=warnings)


# ---------- stop rules ----------

class StopCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class StopResult(BaseModel):
    verdict: str  # "ok" | "flag" | "reject"
    structural_stop: float  # where the rules put it: beyond the level and sweep, plus the buffer
    checks: list[StopCheck]


def check_stop(direction: str, entry: float, stop: float, invalidation: float, p: RiskParams = RiskParams(),
               sweep_extreme: float | None = None, avg_range: float | None = None,
               previous_stop: float | None = None) -> StopResult:
    """invalidation = the structural level that proves the idea wrong (zone edge, swing low/high, OB edge)."""
    bull = direction == "bullish"
    sgn = 1 if bull else -1  # +1: stop below entry
    edge = min(invalidation, sweep_extreme) if bull and sweep_extreme is not None else (
        max(invalidation, sweep_extreme) if sweep_extreme is not None else invalidation)
    structural = edge * (1 - p.stop_buffer_pct / 100) if bull else edge * (1 + p.stop_buffer_pct / 100)
    unit = avg_range if avg_range else entry * 0.01
    checks: list[StopCheck] = []
    side_ok = (entry - stop) * sgn > 0
    checks.append(StopCheck(name="side", passed=side_ok, detail=f"Stop {'below' if bull else 'above'} entry." if side_ok
                            else f"Stop must be {'below' if bull else 'above'} entry for a {'long' if bull else 'short'}."))
    beyond = (structural - stop) * sgn >= -1e-9
    checks.append(StopCheck(name="at_invalidation", passed=beyond, detail=(
        f"Beyond the {'level and sweep wick' if sweep_extreme is not None else 'level'} ({edge:,.2f}) plus the buffer ({structural:,.2f})."
        if beyond else f"Inside structure: a normal sweep of {edge:,.2f} would stop you out. Put it at {structural:,.2f} or beyond.")))
    past = (structural - stop) * sgn
    near = past <= p.far_beyond_ranges * unit
    checks.append(StopCheck(name="not_fixed_distance", passed=near, detail=(
        "Close to the structural level, not a fixed distance." if near else
        f"{past:,.2f} past the structural stop ({past / unit:.1f} {'average ranges' if avg_range else '% of price'}): "
        "looks like a fixed distance or a money limit, not where the idea is wrong.")))
    if avg_range:
        wide = abs(entry - stop) >= p.min_stop_ranges * avg_range
        checks.append(StopCheck(name="not_too_tight", passed=wide, detail=(
            f"Stop distance {abs(entry - stop) / avg_range:.1f} average ranges." if wide else
            f"Only {abs(entry - stop) / avg_range:.2f} average ranges from entry: normal noise can hit it.")))
    if previous_stop is not None:
        widened = (previous_stop - stop) * sgn > 1e-9
        checks.append(StopCheck(name="not_widened", passed=not widened, detail=(
            f"Moved away from price ({previous_stop:,.2f} → {stop:,.2f}): a stop moves toward profit, never away." if widened
            else "Not widened.")))
    hard = {"side", "at_invalidation", "not_widened"}
    verdict = "reject" if any(not c.passed and c.name in hard for c in checks) else (
        "flag" if any(not c.passed for c in checks) else "ok")
    return StopResult(verdict=verdict, structural_stop=round(structural, 2), checks=checks)


# ---------- loss limits ----------

class LossStatus(BaseModel):
    day_r: float
    week_r: float
    daily_limit_r: float
    weekly_limit_r: float
    blocked: bool
    reason: str
    trades_today: int
    trades_this_week: int


class LossLimits:
    """Realised results in R, bucketed by IST trading day and ISO week."""

    def __init__(self) -> None:
        self.results: list[tuple[datetime, float]] = []

    def record(self, ts: datetime, r: float) -> None:
        self.results.append((ts, r))

    def status(self, now: datetime, p: RiskParams) -> LossStatus:
        d, wk = now.astimezone(IST).date(), now.astimezone(IST).isocalendar()[:2]
        day = [r for t, r in self.results if t.astimezone(IST).date() == d]
        week = [r for t, r in self.results if t.astimezone(IST).isocalendar()[:2] == wk]
        dr, wr = sum(day), sum(week)
        reason = ""
        if dr <= -p.daily_limit_r:
            reason = f"Daily loss limit hit ({dr:+.2f}R of -{p.daily_limit_r:g}R): no new trades today."
        elif wr <= -p.weekly_limit_r:
            reason = f"Weekly loss limit hit ({wr:+.2f}R of -{p.weekly_limit_r:g}R): no new trades this week."
        return LossStatus(day_r=round(dr, 3), week_r=round(wr, 3), daily_limit_r=p.daily_limit_r, weekly_limit_r=p.weekly_limit_r,
                          blocked=bool(reason), reason=reason, trades_today=len(day), trades_this_week=len(week))


