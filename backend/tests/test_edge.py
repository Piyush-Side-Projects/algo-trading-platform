from datetime import date, datetime, timedelta, timezone

from app.report.edge import (audit, build_edge, drawdown_curve, expected_longest_losing_streak, r_curve, recovery_needed_pct,
                             runway, streak_fall_pct)
from app.risk.psychology import ExitFill, TradeRecord

IST = timezone(timedelta(hours=5, minutes=30))
D0 = date(2026, 1, 5)


def at(d: date, h: int = 15) -> datetime:
    return datetime(d.year, d.month, d.day, h, 0, tzinfo=IST)


def closed(i: int, r: float, **kw) -> TradeRecord:
    d = D0 + timedelta(days=i)
    return TradeRecord(plan_id=f"p{i}", symbol="A", planned_entry=100, planned_stop=95, planned_targets=[110, 120], created_at=at(d, 9),
                       status="closed", fill_price=100, opened_at=at(d, 10), quantity=10, result_r=r, closed_at=at(d), **kw)


def test_audit_win_rate_expectancy_breakeven():
    recs = [closed(i, r) for i, r in enumerate([3, -1, -1, 3, -1, 0])]
    a = audit(recs, 1.0, 2.0)
    assert (a.trades, a.wins, a.losses, a.win_rate_pct) == (6, 2, 3, 33.3)
    assert (a.avg_win_r, a.avg_loss_r, a.expectancy_r, a.breakeven_win_rate_pct) == (3.0, 1.0, 0.5, 25.0)
    assert a.early_exits == 0 and a.moved_stops == 0  # positive: no audit flags


def test_audit_uses_last_50_and_skips_adopted_and_open():
    recs = [closed(i, -1) for i in range(10)] + [closed(10 + i, 1) for i in range(50)]
    recs.append(closed(80, -5, adopted=True))
    recs.append(TradeRecord(plan_id="open", symbol="B", planned_entry=1, planned_stop=0.5, planned_targets=[2], created_at=at(D0), status="open"))
    a = audit(recs, 1.0, 2.0)
    assert a.trades == 50 and a.win_rate_pct == 100.0 and a.avg_loss_r is None and a.breakeven_win_rate_pct is None


def test_negative_expectancy_counts_early_exits_and_moved_stops():
    early = closed(0, 0.4, exits=[ExitFill(ts=at(D0), price=102, quantity=10, reason="nervous", r=0.4)])
    beyond = closed(1, -1.8)
    recs = [early, beyond, closed(2, -1), closed(3, -1)]
    a = audit(recs, 1.0, 2.0)
    assert a.expectancy_r < 0 and a.early_exits == 1 and a.moved_stops == 1


def test_streaks_and_recovery_math():
    assert streak_fall_pct(1, 10) == 9.6
    assert streak_fall_pct(5, 10) == 40.1
    assert streak_fall_pct(10, 10) == 65.1
    assert expected_longest_losing_streak(0.4) == 7  # 40% win rate over 100 trades: 6-8 losses in a row is normal
    assert expected_longest_losing_streak(1.0) == 0
    assert recovery_needed_pct(-10) == 11.1
    assert recovery_needed_pct(-25) == 33.3
    assert recovery_needed_pct(-50) == 100.0
    assert recovery_needed_pct(None) is None


def test_runway_losses_left():
    a = audit([closed(i, r) for i, r in enumerate([2, -1] * 6)], 1.0, 2.0)
    w = runway(0.5, day_r=-1.0, week_r=-2.5, daily_limit_r=3, weekly_limit_r=6, pause_after_losses=2, a=a)
    assert (w.losses_left_today, w.losses_left_week, w.streak_fall_pct) == (2, 3, 4.9)
    assert w.plan_streak == 6 and w.plan_streak_fall_pct == 3.0
    # a winning day does not add room past the limit; too few trades for a streak estimate
    w2 = runway(1, day_r=2.0, week_r=0, daily_limit_r=3, weekly_limit_r=6, pause_after_losses=2, a=audit([], 1, 2))
    assert w2.losses_left_today == 3 and w2.plan_streak is None


def test_curves_and_build():
    curve = [(D0 + timedelta(days=i), v) for i, v in enumerate([100, 120, 90, 108])]
    assert [p.dd for p in drawdown_curve(curve)] == [0.0, 0.0, -25.0, -10.0]
    recs = [closed(0, 2), closed(0, -1), closed(3, 1)]
    assert [(p.date, p.r) for p in r_curve(recs)] == [("2026-01-05", 1.0), ("2026-01-08", 2.0)]
    e = build_edge(records=recs, curve=curve, max_drawdown_pct=-25.0, risk_pct=1, base_risk_pct=1, big_win_r=2, day_r=0, week_r=0,
                   daily_limit_r=3, weekly_limit_r=6, pause_after_losses=2)
    assert e.recovery.current_drawdown_pct == -10.0 and e.recovery.recovery_needed_pct == 11.1 and e.recovery.max_recovery_pct == 33.3
