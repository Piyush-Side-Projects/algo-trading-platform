"""Trade management: the plan is written before entry and executed, not felt.

* TradePlan: entry, stop, targets (with the share of the position each one closes) and management rules,
  written before the order and locked once the trade is open.
* Stop modes, always on the entry timeframe: leave it alone; move to breakeven only after a BOS in favour
  (a close beyond a written level, or the first BOS on the entry timeframe), never on hope; trail below each
  newly confirmed higher low (lower high for shorts) plus a buffer after each BOS in favour. Stops only move
  toward profit.
* Partial profits: e.g. 50% at T1.
* Four early exits, pre-written only: close back through the zone before the stop, opposing CHoCH on the
  entry timeframe, a major scheduled event (RBI policy, Budget, results: a date list), and a time stop.
  Feelings never count.
* Lifecycle simulator: replays a plan on candles and reports every step in R.
* A widened stop or moved target is refused once the trade is open.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Literal, Sequence

from pydantic import BaseModel, Field, model_validator

from app.core.models import Candle

STOP_MODES = ("leave", "breakeven_after_bos", "trail_structure")
VALID_EXITS = {"stop", "target", "average", "zone_close", "opposing_choch", "news", "time_stop", "trail", "results"}
EXIT_TEXT = {
    "stop": "stop hit", "target": "target hit", "average": "closed under its average, by the sell rule", "zone_close": "closed back through the zone before the stop",
    "opposing_choch": "opposing CHoCH on the entry timeframe", "news": "major scheduled event next session",
    "time_stop": "time stop: price went nowhere", "trail": "closed too far under its best close", "results": "its profit stopped growing", "end": "still open at the last candle",
}


class TargetLeg(BaseModel):
    price: float
    close_pct: float = Field(gt=0, le=100, description="% of the starting position closed here; the last target closes the rest.")
    label: str = ""


class ManagementRules(BaseModel):
    timeframe: str = Field("1d", description="Entry timeframe. Stops, CHoCH and the time stop are read on this timeframe only.")
    stop_mode: str = Field("breakeven_after_bos", description="leave | breakeven_after_bos | trail_structure")
    breakeven_level: float | None = Field(None, description="Move to breakeven after a CLOSE beyond this level (e.g. the last swing high). "
                                                             "None = the first BOS in favour on the entry timeframe.")
    trail_buffer_pct: float = Field(0.05, ge=0, le=2, description="Buffer beyond the higher low / lower high when trailing.")
    exit_zone_close: float | None = Field(None, description="Exit early if a candle closes beyond this level (the zone's far edge).")
    exit_on_opposing_choch: bool = True
    news_dates: list[date] = Field(default_factory=list, description="Major scheduled events (RBI policy, Budget, results). Exit at the close before one.")
    time_stop_candles: int = Field(12, ge=1, le=200, description="Time stop: candles after entry (typical: 10-15 on the entry timeframe).")
    time_stop_progress_r: float = Field(1.0, ge=0, le=10, description="...if price has not reached this many R in favour by then.")

    @model_validator(mode="after")
    def _mode(self):
        if self.stop_mode not in STOP_MODES:
            raise ValueError(f"stop_mode must be one of {STOP_MODES}")
        return self


class TradePlan(BaseModel):
    id: str = ""
    symbol: str
    direction: str = Field("bullish", pattern="^(bullish|bearish)$")
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    targets: list[TargetLeg] = Field(min_length=1)
    rules: ManagementRules = ManagementRules()
    note: str = ""
    invalidation: float | None = Field(None, description="Structural level that proves the idea wrong (for the tight-stop check).")
    avg_range: float | None = Field(None, description="Average candle range on the entry timeframe (for the tight-stop check).")
    setup_grade: str | None = Field(None, description="Setup grade from the confluence scorer (A-D). C/D counts as a tilt sign.")
    checklist_done: bool = Field(False, description="The pre-trade checklist was gone through. False counts as a tilt sign.")
    status: str = "planned"  # planned | open | closed | cancelled
    locked: bool = False
    created_at: datetime | None = None
    # the impulse range that broke structure (low and high of the leg). Optional; when given, the risk
    # gate checks the entry is in discount (long) / premium (short).
    range_low: float | None = Field(None, gt=0)
    range_high: float | None = Field(None, gt=0)
    # the inducement low (high) in front of the real zone. When given, a buy at or above it is buying the bait.
    inducement_level: float | None = Field(None, gt=0)
    # the open of the AMD candle (week on Daily / 4H) and the manipulation low. With both the
    # best buy is below the open, and the stop must sit beyond the manipulation extreme.
    period_open: float | None = Field(None, gt=0)
    manipulation_low: float | None = Field(None, gt=0)
    # the qualifying leg, wick to wick (origin = sweep extreme, extreme = the leg's high), and the entry
    # method. With the leg, a buy must be in the 62-79% zone and the stop beyond the origin (not at 79%).
    ote_origin: float | None = Field(None, gt=0)
    ote_extreme: float | None = Field(None, gt=0)
    entry_method: Literal["limit", "confirm"] | None = None
    # a plan labelled "seven_stage" must carry its stage record (all 7 passed) and the
    # rules version it was checked under (frozen-rules guard and live-risk rollout in the gate).
    entry_model: str | None = Field(None, pattern="^(seven_stage|breakout|multibagger|strong|notice|)$")
    # "breakout" plans (calls/breakout.py): the way this trade is sold, fixed at the buy (backtest/exits.py). They have no real target:
    # `targets` holds the replay's far limit, which is never shown or acted on.
    exit_rule: str | None = None
    stages_passed: int | None = Field(None, ge=0, le=7)
    first_failed_stage: str | None = None
    rules_version: str | None = Field(None, max_length=40)
    # the key-level break this trade is built on and its five-sign verdict (from the chart). A buy needs
    # a breakout of a high (on the retest) or a sweep of a low (after the CHoCH); mixed / developing = pass.
    break_side: Literal["up", "down"] | None = None
    break_verdict: Literal["sweep", "breakout", "mixed", "developing"] | None = None
    # the zone type the plan trades. A mitigation block (no sweep before the break) gets reduced risk.
    zone_kind: str | None = Field(None, pattern="^(breaker|mitigation|)$")

    @model_validator(mode="after")
    def _shape(self):
        bull = self.direction == "bullish"
        if not self.locked and ((self.stop >= self.entry) if bull else (self.stop <= self.entry)):
            raise ValueError("the stop must be on the losing side of the entry")  # once open it may trail past entry
        prices = [t.price for t in self.targets]
        if any((p <= self.entry) if bull else (p >= self.entry) for p in prices):
            raise ValueError("every target must be on the profit side of the entry")
        if prices != sorted(prices, reverse=not bull):
            raise ValueError("targets must be in order, nearest first")
        if (self.range_low is None) != (self.range_high is None) or (self.range_low and self.range_low >= self.range_high):
            raise ValueError("give both ends of the range, low below high")
        if sum(t.close_pct for t in self.targets[:-1]) >= 100:
            raise ValueError("earlier targets close the whole position: leave some for the last target")
        return self

    def r_of(self, price: float) -> float:
        risk = abs(self.entry - self.stop)
        return ((price - self.entry) if self.direction == "bullish" else (self.entry - price)) / risk


# ---------- lifecycle simulator ----------

class LifeEvent(BaseModel):
    index: int
    ts: datetime
    kind: str  # entry | partial | target | stop | stop_moved | exit
    price: float
    shares: int = 0
    r: float = 0.0  # R banked by this step, as a share of the full position's 1R
    detail: str = ""


class Lifecycle(BaseModel):
    shares: int
    events: list[LifeEvent]
    result_r: float
    pnl: float
    exit_reason: str
    stop_moves: int


def simulate_plan(plan: TradePlan, candles: Sequence[Candle], entry_index: int, shares: int,
                  swings: Sequence = (), events: Sequence = ()) -> Lifecycle:
    """Walk the plan forward from entry_index (filled at plan.entry). Conservative: stop before target when one
    candle touches both. Close-based rules (zone close, CHoCH, event, time stop, stop moves) act at the close.
    swings / events: the entry timeframe's structure (objects with kind/price/index/confirmed_index and
    kind/direction/index)."""
    bull = plan.direction == "bullish"
    r1 = abs(plan.entry - plan.stop) * shares  # money of the full position's 1R
    rules = plan.rules
    left, stop, best, banked = shares, plan.stop, plan.entry, 0.0
    c0 = candles[entry_index]
    log = [LifeEvent(index=entry_index, ts=c0.ts, kind="entry", price=plan.entry, shares=shares,
                     detail=f"{shares} shares, stop {plan.stop:,.2f}, 1R = ₹{r1:,.0f}")]
    legs = list(plan.targets)
    news = set(rules.news_dates)
    moves, be_done = 0, False

    def close(k: int, px: float, n: int, kind: str, detail: str) -> None:
        nonlocal left, banked
        pnl = (px - plan.entry) * n if bull else (plan.entry - px) * n
        banked += pnl
        left -= n
        log.append(LifeEvent(index=k, ts=candles[k].ts, kind=kind, price=round(px, 2), shares=n,
                             r=round(pnl / r1, 3) if r1 else 0.0, detail=detail))

    reason = "end"
    for k in range(entry_index + 1, len(candles)):
        c = candles[k]
        if (c.low <= stop) if bull else (c.high >= stop):
            close(k, stop, left, "stop", "stop at breakeven" if stop == plan.entry else ("trailed stop" if stop != plan.stop else "stop hit"))
            reason = "stop"
            break
        while legs and ((c.high >= legs[0].price) if bull else (c.low <= legs[0].price)):
            leg = legs.pop(0)
            n = left if not legs else min(left, int(math.floor(shares * leg.close_pct / 100)))
            close(k, leg.price, n, "target" if not legs else "partial", leg.label or ("final target" if not legs else "partial"))
        if left <= 0:
            reason = "target"
            break
        best = max(best, c.high) if bull else min(best, c.low)
        # ---- pre-written early exits, at the close ----
        why = None
        if rules.exit_zone_close is not None and ((c.close < rules.exit_zone_close) if bull else (c.close > rules.exit_zone_close)):
            why = "zone_close"
        elif rules.exit_on_opposing_choch and any(e.kind == "CHoCH" and e.index == k and e.direction != plan.direction for e in events):
            why = "opposing_choch"
        elif news and k + 1 < len(candles) and candles[k + 1].ts.date() in news:
            why = "news"
        elif k - entry_index >= rules.time_stop_candles and plan.r_of(best) < rules.time_stop_progress_r:
            why = "time_stop"
        if why:
            close(k, c.close, left, "exit", EXIT_TEXT[why])
            reason = why
            break
        # ---- stop management, at the close, toward profit only ----
        new = stop
        bos_now = any(e.kind == "BOS" and e.index == k and e.direction == plan.direction for e in events)
        if rules.stop_mode == "breakeven_after_bos" and not be_done:
            lvl = rules.breakeven_level
            hit = ((c.close > lvl) if bull else (c.close < lvl)) if lvl is not None else bos_now
            if hit:
                new, be_done = plan.entry, True
        elif rules.stop_mode == "trail_structure" and bos_now:
            pts = [s for s in swings if s.kind == ("low" if bull else "high") and s.index > entry_index and s.confirmed_index <= k]
            if pts:
                s = max(pts, key=lambda x: x.confirmed_index)
                new = s.price * (1 - rules.trail_buffer_pct / 100) if bull else s.price * (1 + rules.trail_buffer_pct / 100)
        if (new > stop) if bull else (new < stop):
            stop = round(new, 2)
            moves += 1
            log.append(LifeEvent(index=k, ts=c.ts, kind="stop_moved", price=stop,
                                 detail="breakeven after BOS" if stop == plan.entry else "trailed below the new higher low" if bull else "trailed above the new lower high"))
    else:
        last = candles[-1]
        if left > 0:
            pnl = (last.close - plan.entry) * left if bull else (plan.entry - last.close) * left
            banked += pnl  # marked to market, still open
    return Lifecycle(shares=shares, events=log, result_r=round(banked / r1, 3) if r1 else 0.0, pnl=round(banked, 2),
                     exit_reason=EXIT_TEXT.get(reason, reason), stop_moves=moves)


# ---------- plan changes, as validation ----------

class Amendment(BaseModel):
    stop: float | None = None
    targets: list[TargetLeg] | None = None
    timeframe: str | None = None  # the timeframe the change was read on
    bos_confirmed: bool = False  # a BOS in favour has printed on the entry timeframe


class AmendResult(BaseModel):
    accepted: bool
    errors: list[str]
    warnings: list[str]
    plan: TradePlan


def amend_plan(plan: TradePlan, a: Amendment, current_price: float | None = None) -> AmendResult:
    """Mistakes 1 (widened stop) and 5 (moved target) are refused once the trade is open. Mistake 2 (breakeven
    before a BOS) and 4 (managing on another timeframe) are warnings. Mistake 3 (cutting winners, holding
    losers) is caught at exit: see exit_check."""
    bull = plan.direction == "bullish"
    errors, warnings = [], []
    upd = {}
    if a.stop is not None:
        if plan.locked and ((a.stop < plan.stop) if bull else (a.stop > plan.stop)):
            errors.append(f"Stop widened ({plan.stop:,.2f} → {a.stop:,.2f}): a stop moves toward profit, never away.")
        else:
            if current_price is not None and ((a.stop >= current_price) if bull else (a.stop <= current_price)):
                errors.append("The stop must stay on the losing side of the current price.")
            if abs(a.stop - plan.entry) < 1e-9 and plan.rules.stop_mode != "leave" and not a.bos_confirmed:
                warnings.append("Breakeven before a BOS in favour: entry areas get swept. The plan says breakeven only after structure breaks.")
            upd["stop"] = a.stop
    if a.targets is not None:
        if plan.locked:
            errors.append("Targets are locked once the trade is open: moving them mid-trade is greed, not the plan.")
        else:
            upd["targets"] = a.targets
    if a.timeframe and a.timeframe != plan.rules.timeframe:
        warnings.append(f"Managed on {a.timeframe}, but the trade was entered on {plan.rules.timeframe}: manage on the entry timeframe.")
    new = plan
    if not errors and upd:
        new = TradePlan.model_validate({**plan.model_dump(), **{k: v if k != "targets" else [t.model_dump() for t in v] for k, v in upd.items()}})
    return AmendResult(accepted=not errors, errors=errors, warnings=warnings, plan=new)


def exit_check(plan: TradePlan, reason: str | None, open_r: float) -> list[str]:
    """Early exits must be one of the pre-written reasons. Feelings never count."""
    if reason in VALID_EXITS:
        return []
    w = [f"'{reason or 'no reason'}' is not a pre-written exit (valid: zone close, opposing CHoCH, scheduled event, time stop, stop, target)."]
    if open_r > 0:
        w.append("Cutting a winner short before its target.")
    return w
