"""External vs internal range liquidity, ranking and the final target."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from app.analysis.range_liquidity import (LiqLevel, LiquidityRankParams, build_levels, current_levels, period_levels,
                                          pool_levels, rank_targets, swept_scope)
from app.core.models import Candle

T0 = datetime(2026, 3, 2, 3, 45, tzinfo=timezone.utc)  # a Monday, 09:15 IST


def _daily(rows):
    return [Candle(ts=T0 + timedelta(days=i), open=o, high=h, low=lo, close=c, volume=1000) for i, (o, h, lo, c) in enumerate(rows)]


def _lv(side, level, scope, tag, rank, start=0, end=None, touches=1, period=None, period_end=None):
    name = f"{period} {'high' if side == 'buy_side' else 'low'}" if period else tag.lower()
    return LiqLevel(side=side, level=level, scope=scope, tag=tag, name=name, tf_rank=rank, touches=touches,
                    start_index=start, end_index=end, period=period, period_end=period_end)


def test_period_levels_week_and_month_live_until_taken():
    rows = [(100, 101 + (i % 3), 99 - (i % 2), 100) for i in range(21)]
    rows[9] = (100, 110, 99, 100)  # week 2 high (days 7-13)
    rows[18] = (100, 112, 99, 100)  # takes it in week 3
    lv = period_levels(_daily(rows), 1440)
    wh = [x for x in lv if x.period == "week" and x.side == "buy_side"]
    # Week 1 may be cut off by the data start and week 3 is still open: only week 2 is a level.
    assert [x.level for x in wh] == [110] and wh[0].start_index == 14 and wh[0].end_index == 18
    assert all(x.scope == "external" for x in lv)


def test_pools_split_external_and_internal():
    pools = [NS(side="buy_side", level=120, kind="swing", significance="minor", touches=1, start_index=3, end_index=None, status="active"),
             NS(side="buy_side", level=130, kind="equal", significance="minor", touches=2, start_index=5, end_index=None, status="active"),
             NS(side="sell_side", level=90, kind="swing", significance="major", touches=1, start_index=4, end_index=None, status="active"),
             NS(side="buy_side", level=140, kind="swing", significance="major", touches=1, start_index=4, end_index=None, status="merged")]
    lv = pool_levels(pools)
    assert [(x.level, x.scope) for x in lv] == [(120, "internal"), (130, "external"), (90, "external")]
    assert lv[1].tag == "EQH×2"


def test_target_is_best_ranked_external_and_internal_levels_are_steps():
    levels = [
        _lv("buy_side", 108, "internal", "minor high", 0, start=40),
        _lv("buy_side", 112, "external", "Swing high", 1, start=45),
        _lv("buy_side", 118, "external", "WH", 4, start=10, period="week", period_end=9),  # older, higher timeframe
        _lv("buy_side", 125, "external", "WH", 4, start=5, end=30, period="week", period_end=4),  # already taken
        _lv("buy_side", 160, "external", "MH", 5, start=2, period="month", period_end=1),  # too far (> 8R)
    ]
    pick = rank_targets(levels, 50, "bullish", beyond=105, ref=100, risk=5)
    assert pick.final.price == 118 and pick.final.scope == "external" and pick.final.r == 3.6
    assert pick.final.tag == "PWH" and "previous week high" in pick.final.why
    assert [s.price for s in pick.steps] == [108, 112]  # between T1 and the target, nearest first
    assert all(s.price != 125 for s in pick.steps)  # taken levels are gone


def test_equal_highs_beat_a_lone_swing_and_nearest_wins_ties():
    levels = [_lv("buy_side", 110, "external", "Swing high", 1, start=40),
              _lv("buy_side", 115, "external", "EQH×3", 1, start=40, touches=3)]
    assert rank_targets(levels, 50, "bullish", 105, 100, 5).final.price == 115
    same = [_lv("buy_side", 110, "external", "Swing high", 1, start=40), _lv("buy_side", 115, "external", "Swing high", 1, start=40)]
    assert rank_targets(same, 50, "bullish", 105, 100, 5).final.price == 110  # the nearest clean level gets the path bonus


def test_falls_back_to_internal_when_no_external_left():
    pick = rank_targets([_lv("buy_side", 109, "internal", "minor high", 0, start=1)], 10, "bullish", 105, 100, 5)
    assert pick.final.price == 109 and pick.final.scope == "internal"
    assert rank_targets([], 10, "bullish", 105, 100, 5).final is None


def test_stacked_levels_merge_into_one_pool():
    levels = [_lv("buy_side", 118.0, "external", "WH", 4, start=10, period="week", period_end=9),
              _lv("buy_side", 118.05, "external", "EQH×2", 1, start=12, touches=2)]
    pick = rank_targets(levels, 50, "bullish", 105, 100, 5)
    assert pick.final.price == 118.05 and pick.final.tag == "PWH + EQH×2" and not pick.steps


def test_swept_scope_flags_internal_inducement():
    pools = [NS(id=0, side="sell_side", level=95, kind="swing", significance="minor", touches=1, start_index=1, end_index=8, status="swept"),
             NS(id=1, side="sell_side", level=90, kind="equal", significance="minor", touches=2, start_index=1, end_index=9, status="swept")]
    lv = pool_levels(pools)
    assert swept_scope(lv, NS(index=8, side="sell_side", direction="bullish", pool_id=0), pools) == ("internal", "minor low")
    assert swept_scope(lv, NS(index=9, side="sell_side", direction="bullish", pool_id=1), pools) == ("external", "EQL×2")
    wl = lv + [_lv("sell_side", 95.1, "external", "WL", 4, start=2, end=8, period="week", period_end=1)]
    assert swept_scope(wl, NS(index=8, side="sell_side", direction="bullish", pool_id=0), pools) == ("external", "PWL")


def test_current_levels_lists_external_both_sides():
    levels = [_lv("buy_side", 110, "external", "Swing high", 1), _lv("buy_side", 105, "internal", "minor high", 0),
              _lv("sell_side", 90, "external", "EQL×2", 1, touches=2), _lv("sell_side", 95, "external", "Swing low", 1, end=3)]
    out = current_levels(levels, 10, 100)
    assert [(x.price, x.side) for x in out] == [(110, "buy_side"), (90, "sell_side")]


def test_build_levels_without_interval_has_no_period_levels():
    c = _daily([(100, 101, 99, 100)] * 30)
    assert build_levels(c, None, [], []) == [] and build_levels(c, 1440, [], []) != []


def test_trap_must_take_external_liquidity():
    from tests.test_seven_stage import _run  # same fixture: the sweep's pool is a minor swing low
    import app.analysis.seven_stage as m
    real = m.swept_scope
    m.swept_scope = lambda lv, sw, pools: ("internal", "minor low")
    try:
        s = _run().setups[0]
        assert s.first_failed == "trap" and "inducement" in s.stages[3].detail
    finally:
        m.swept_scope = real
    assert _run().setups[0].first_failed is None
    assert LiquidityRankParams().trap_external == 1
