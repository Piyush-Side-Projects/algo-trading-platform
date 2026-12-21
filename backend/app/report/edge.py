"""Edge and survival numbers for the Report tab, all in R.

- Trade audit: the last AUDIT_TRADES closed trades booked from Kite (adopted holdings left out). Win rate =
  trades above 0R / all; average win and average loss in R (loss shown as a positive number); expectancy =
  the average R per trade (= win rate x average win - loss rate x average loss when there are no scratches).
  Break-even win rate = average loss / (average win + average loss). When expectancy is negative, the audit counts
  the trades that show an early exit (sold a winner before T1 for no plan reason) or a moved stop (breakeven
  before a BOS in favour, a widened stop, or a loss closed beyond -1R), because shrunken wins and grown losses come
  before blaming the entry.
- Loss-streak runway at the risk per trade used now: losses left before the daily / weekly loss limit, the account
  fall after 10 losses in a row (1R is re-sized from equity after each loss, so the fall is 1 - (1 - risk)^n),
  and the longest losing streak to plan for in 100 trades at the audit's win rate, ln(100 p) / ln(1 / (1 - p)).
- Recovery: the gain that takes the account back to its peak from the current drawdown, 1 / (1 + dd) - 1, and the
  same for the worst drawdown so far.
- R curve: cumulative R by IST close day. Drawdown curve: % below the running peak of the equity curve, per day.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel

from app.risk.psychology import PsychParams, TradeRecord, behaviour_flags

IST = timezone(timedelta(hours=5, minutes=30))
AUDIT_TRADES = 50
PLAN_STREAK_TRADES = 100
STREAK_SHOWN = 10
MIN_TRADES_FOR_STREAK = 10
EXIT_FLAGS = {"early_exit"}
STOP_FLAGS = {"early_breakeven", "holding_loser"}


class Audit(BaseModel):
    trades: int = 0
    target: int = AUDIT_TRADES
    wins: int = 0
    losses: int = 0
    win_rate_pct: float | None = None
    avg_win_r: float | None = None
    avg_loss_r: float | None = None  # positive number
    expectancy_r: float | None = None
    breakeven_win_rate_pct: float | None = None
    early_exits: int = 0  # trades with an early exit (counted only when expectancy < 0)
    moved_stops: int = 0  # trades with a moved / widened stop or a loss beyond -1R (only when expectancy < 0)


class Runway(BaseModel):
    risk_pct: float  # risk per trade used now (after any cut)
    losses_left_today: int
    losses_left_week: int
    daily_limit_r: float
    weekly_limit_r: float
    pause_after_losses: int
    streak_shown: int = STREAK_SHOWN
    streak_fall_pct: float  # account fall after STREAK_SHOWN losses in a row
    plan_streak: int | None = None  # longest losing streak to expect in PLAN_STREAK_TRADES trades
    plan_streak_fall_pct: float | None = None


class Recovery(BaseModel):
    current_drawdown_pct: float | None = None
    recovery_needed_pct: float | None = None
    max_drawdown_pct: float | None = None
    max_recovery_pct: float | None = None


class RPoint(BaseModel):
    date: str
    r: float  # cumulative R at the close of this day


class DdPoint(BaseModel):
    date: str
    dd: float  # % below the running peak, <= 0


class Edge(BaseModel):
    audit: Audit = Audit()
    runway: Runway | None = None
    recovery: Recovery = Recovery()
    r_curve: list[RPoint] = []
    drawdown: list[DdPoint] = []


def _day(t: datetime) -> date:
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(IST).date()


def closed_trades(records: list[TradeRecord]) -> list[TradeRecord]:
    done = [r for r in records if r.status == "closed" and r.result_r is not None and r.closed_at and not r.adopted]
    return sorted(done, key=lambda r: r.closed_at)


def audit(records: list[TradeRecord], risk_pct: float, big_win_r: float, n: int = AUDIT_TRADES) -> Audit:
    done = closed_trades(records)
    last = done[-n:]
    if not last:
        return Audit(target=n)
    rs = [r.result_r for r in last]
    wins = [x for x in rs if x > 0]
    losses = [-x for x in rs if x < 0]
    avg_w = sum(wins) / len(wins) if wins else None
    avg_l = sum(losses) / len(losses) if losses else None
    exp = sum(rs) / len(rs)
    be = avg_l / (avg_w + avg_l) * 100 if avg_w and avg_l else None
    a = Audit(trades=len(last), target=n, wins=len(wins), losses=len(losses), win_rate_pct=round(len(wins) / len(rs) * 100, 1),
              avg_win_r=None if avg_w is None else round(avg_w, 2), avg_loss_r=None if avg_l is None else round(avg_l, 2),
              expectancy_r=round(exp, 2), breakeven_win_rate_pct=None if be is None else round(be, 1))
    if exp < 0:
        for r in last:
            codes = {f.code for f in behaviour_flags(r, done, risk_pct, big_win_r, PsychParams())}
            a.early_exits += bool(codes & EXIT_FLAGS)
            a.moved_stops += bool(codes & STOP_FLAGS)
    return a


def streak_fall_pct(risk_pct: float, losses: int) -> float:
    return round((1 - (1 - risk_pct / 100) ** losses) * 100, 1)


def expected_longest_losing_streak(win_rate: float, trades: int = PLAN_STREAK_TRADES) -> int:
    """Longest run of losses to expect in `trades` trades at this win rate (0-1)."""
    q = 1 - win_rate
    if q <= 0:
        return 0
    if win_rate <= 0:
        return trades
    return max(1, round(math.log(trades * win_rate) / math.log(1 / q)))


def runway(risk_pct: float, day_r: float, week_r: float, daily_limit_r: float, weekly_limit_r: float,
           pause_after_losses: int, a: Audit) -> Runway:
    left = lambda limit, used: max(0, math.floor(limit + min(used, 0.0) + 1e-9))
    out = Runway(risk_pct=round(risk_pct, 2), losses_left_today=left(daily_limit_r, day_r), losses_left_week=left(weekly_limit_r, week_r),
                 daily_limit_r=daily_limit_r, weekly_limit_r=weekly_limit_r,
                 pause_after_losses=pause_after_losses, streak_fall_pct=streak_fall_pct(risk_pct, STREAK_SHOWN))
    if a.trades >= MIN_TRADES_FOR_STREAK and a.win_rate_pct is not None:
        out.plan_streak = expected_longest_losing_streak(a.win_rate_pct / 100)
        out.plan_streak_fall_pct = streak_fall_pct(risk_pct, out.plan_streak)
    return out


def recovery_needed_pct(dd_pct: float | None) -> float | None:
    if dd_pct is None or dd_pct <= -100:
        return None
    return round((1 / (1 + dd_pct / 100) - 1) * 100, 1)


def drawdown_curve(curve: list[tuple[date, float]]) -> list[DdPoint]:
    peak, out = 0.0, []
    for d, v in curve:
        peak = max(peak, v)
        out.append(DdPoint(date=d.isoformat(), dd=round((v / peak - 1) * 100, 2) if peak > 0 else 0.0))
    return out


def r_curve(records: list[TradeRecord]) -> list[RPoint]:
    by: dict[date, float] = {}
    for r in closed_trades(records):
        d = _day(r.closed_at)
        by[d] = by.get(d, 0.0) + r.result_r
    total, out = 0.0, []
    for d in sorted(by):
        total += by[d]
        out.append(RPoint(date=d.isoformat(), r=round(total, 2)))
    return out


def build_edge(*, records: list[TradeRecord], curve: list[tuple[date, float]], max_drawdown_pct: float | None,
               risk_pct: float, base_risk_pct: float, big_win_r: float, day_r: float, week_r: float, daily_limit_r: float,
               weekly_limit_r: float, pause_after_losses: int) -> Edge:
    a = audit(records, base_risk_pct, big_win_r)
    dd = drawdown_curve(curve) if len(curve) >= 2 else []
    cur = dd[-1].dd if dd else None
    rec = Recovery(current_drawdown_pct=cur, recovery_needed_pct=recovery_needed_pct(cur),
                   max_drawdown_pct=max_drawdown_pct, max_recovery_pct=recovery_needed_pct(max_drawdown_pct))
    return Edge(audit=a, runway=runway(risk_pct, day_r, week_r, daily_limit_r, weekly_limit_r, pause_after_losses, a),
                recovery=rec, r_curve=r_curve(records), drawdown=dd)
