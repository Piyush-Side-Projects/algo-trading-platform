"""Reading the candles at the call's demand zone: defended / broken / waiting, approach speed, the five questions."""
from datetime import datetime, timedelta, timezone

from app.analysis.orderblocks import OrderBlock
from app.analysis.zone_read import ZoneReadParams, read_zone
from app.core.models import Candle

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def bar(i, o, c, up=0.3, lo=0.3, vol=1000.0):
    return Candle(ts=T0 + timedelta(days=i), open=o, high=max(o, c) + up, low=min(o, c) - lo, close=c, volume=vol)


def base():
    """Flat ₹100 base, an order block (down candle) at 99–100.5, a high-volume move up to ~112, then a pullback."""
    c = [bar(i, 100 if i % 2 else 100.6, 100.6 if i % 2 else 100) for i in range(30)]
    c.append(bar(30, 100.2, 99.2, up=0.3, lo=0.2))  # the order block: 99.0–100.5
    px = 99.2
    for i in range(31, 34):  # displacement
        c.append(bar(i, px, px + 3.5, vol=3000))
        px += 3.5
    for i in range(34, 38):  # drift up
        c.append(bar(i, px, px + 0.6))
        px += 0.6
    return c, px


def ob():
    return OrderBlock(id=1, direction="bullish", index=30, ts=T0 + timedelta(days=30), high=100.5, low=99.0, displacement_end=33,
                      known_index=33, displacement=5.0, checks=[], criteria_met=3, valid=True, location=["bos"])


def pullback(c, px, moves, vol=800.0, start=38):
    for k, m in enumerate(moves):
        c.append(bar(start + k, px, px + m, vol=vol))
        px += m
    return c, px


def test_defended_by_wick_close_away_and_volume():
    c, px = base()
    c, px = pullback(c, px, [-3.0, -2.5, -2.0, -1.5, -1.2, -0.8])  # shrinking into the zone, falling volume
    c.append(bar(44, px, px + 1.8, up=0.2, lo=px - 99.4, vol=2600))  # long lower wick into the zone, close up, high volume
    r = read_zone(c, None, [ob()], [], [], [], "bullish", "1w")
    assert r.kind == "OB" and r.source == "nearest"
    assert r.state == "defended", r.say
    assert r.approach == "slowing"
    assert r.volume_confirmed and r.hold_buy is None
    assert [q.key for q in r.questions] == ["approach", "tests", "wick", "close", "volume", "structure"]
    assert r.questions[1].tone == "good" and r.questions[4].tone == "good"
    assert any("Displacement" in o for o in r.origin)


def test_thin_pushback_is_only_testing():
    c, px = base()
    c, px = pullback(c, px, [-3.0, -2.5, -2.0, -1.5, -1.2, -0.8])
    c.append(bar(44, px, px + 1.8, up=0.2, lo=px - 99.4, vol=500))
    r = read_zone(c, None, [ob()], [], [], [], "bullish", "1w")
    assert r.state == "testing" and not r.volume_confirmed
    assert r.hold_buy is None


def test_broken_by_a_big_fast_candle_holds_the_buy_even_if_weekly_is_bullish():
    c, px = base()
    c, px = pullback(c, px, [-1.0, -1.0, -3.0, -3.5])
    c.append(bar(42, px, 96.0, up=0.1, lo=0.1, vol=4000))  # slices through 99.0 on high volume
    r = read_zone(c, None, [ob()], [], [], [], "bullish", "1w")
    assert r.state == "broken" and r.break_quality == "sliced"
    assert r.hold_buy and "broken" in r.hold_buy.lower()
    q5 = r.questions[-1]
    assert q5.tone == "bad" and "candles win" in q5.answer


def test_reclaim_clears_the_break():
    c, px = base()
    c, px = pullback(c, px, [-1.0, -1.0, -3.0, -3.5])
    c.append(bar(42, px, 98.0, vol=1500))
    c.append(bar(43, 98.0, 101.5, vol=1500))  # close back above the zone top
    c.append(bar(44, 101.5, 104.0))
    c.append(bar(45, 104.0, 106.0))
    r = read_zone(c, None, [ob()], [], [], [], "bullish", "1w")
    assert r.state != "broken" and r.hold_buy is None


def test_waiting_far_above_and_approaching_fast():
    c, px = base()
    r = read_zone(c, None, [ob()], [], [], [], None, "1w")
    assert r.state == "waiting"
    assert all(q.tone == "na" for q in r.questions[2:5])
    c2, px2 = base()
    c2, px2 = pullback(c2, px2, [-3.0, -3.5, -4.0], vol=1500)  # big bodies, small wicks, heading down
    r2 = read_zone(c2, None, [ob()], [], [], [], None, "1w", p=ZoneReadParams(approach_distance=3.0))
    assert r2.approach == "fast"


def test_no_zone_far_below():
    c, px = base()
    c, px = pullback(c, px, [5.0] * 10)  # runs far away from the zone
    assert read_zone(c, None, [ob()], [], [], [], None, "1w") is None


def test_after_a_defended_visit_price_runs_away_and_the_read_waits():
    c, px = base()
    c, px = pullback(c, px, [-3.0, -2.5, -2.0, -1.5, -1.2, -0.8])
    c.append(bar(44, px, px + 1.8, up=0.2, lo=px - 99.4, vol=2600))
    px += 1.8
    c, px = pullback(c, px, [2.0] * 4, start=45)
    r = read_zone(c, None, [ob()], [], [], [], "bullish", "1w")
    assert r.state == "waiting" and "defended on the last visit" in r.say
    assert r.reaction_index == 44
