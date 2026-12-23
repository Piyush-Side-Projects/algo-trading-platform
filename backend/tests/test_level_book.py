"""Level fatigue (tests a level has held) and the volume profile reads for the call: path to target, stop area."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from app.analysis.level_book import (BookParams, count_tests, fatigue, migration, path_read, read_book, stop_read,
                                    support_words)
from app.analysis.volume import VolumeParams, value_area
from app.analysis.orderblocks import OrderBlock
from app.analysis.range_liquidity import LiqLevel, rank_targets
from app.analysis.volume import ProfileRow, VolumeProfile
from app.analysis.zone_read import read_zone
from app.core.models import Candle

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def bar(i, o, c, up=0.3, lo=0.3, vol=1000.0):
    return Candle(ts=T0 + timedelta(days=i), open=o, high=max(o, c) + up, low=min(o, c) - lo, close=c, volume=vol)


def bounces(level, heights, start=0, base_len=20):
    """Price sits well above `level`, then drops to it and bounces `heights[k]` above it, once per height."""
    c = [bar(i, level + 6, level + 6.2) for i in range(base_len)]
    px = level + 6.2
    i = base_len
    for h in heights:
        while px - 1.5 > level:  # down to the level
            c.append(bar(i, px, px - 1.5, lo=0.2)); px -= 1.5; i += 1
        c.append(bar(i, px, level + 0.5, lo=px - level - 0.5 + 0.1)); px = level + 0.5; i += 1  # touch: wick to the level
        while px < level + h:  # bounce
            c.append(bar(i, px, px + 1.5, lo=0.2)); px += 1.5; i += 1
    return c


def test_counts_each_held_test_and_the_shrinking_bounces():
    c = bounces(100, [6, 4, 2.5])
    t = count_tests(c, 100, 100, "support", 0, len(c) - 1, BookParams())
    assert len(t.tests) == 3 and t.broke is None
    assert t.bounces[0] > t.bounces[1] > t.bounces[2]


def test_a_close_through_ends_the_count():
    c = bounces(100, [6])
    c.append(bar(len(c), c[-1].close, 97))  # closes below
    t = count_tests(c, 100, 100, "support", 0, len(c) - 1, BookParams())
    assert t.broke == len(c) - 1 and len(t.tests) == 1


def test_fatigue_grades():
    p = BookParams()
    assert [fatigue(n, p) for n in (0, 1, 2, 3, 5)] == ["fresh", "tested", "worn", "exhausted", "exhausted"]
    assert support_words(0, [], p)[1] == "good" and support_words(3, [3, 2, 1], p)[1] == "bad"
    assert "break is likely" in support_words(3, [3, 2, 1], p)[0]


def test_zone_held_three_times_holds_the_next_buy():
    c = bounces(100, [7, 6.5, 9])  # three visits held, each bounce clear of the zone
    c.append(bar(len(c), c[-1].close, c[-1].close - 1.5, lo=0.2))  # heading back down for a 4th, not there yet
    ob = OrderBlock(id=1, direction="bullish", index=2, ts=T0, high=100.6, low=99.6, displacement_end=3, known_index=3,
                    displacement=3.0, checks=[], criteria_met=3, valid=True, location=["bos"])
    r = read_zone(c, None, [ob], [], [], [], "bullish", "1w")
    assert r.tests >= 3 and r.fatigue == "exhausted", (r.tests, r.state)
    assert r.hold_buy and "used up" in r.hold_buy
    assert r.questions[1].key == "tests" and r.questions[1].tone == "bad"
    # A 4th visit that is defended with volume is not held: the candles at the zone win.
    c2 = bounces(100, [6, 4.5, 3.5, 3])
    d = read_zone(c2, None, [ob], [], [], [], "bullish", "1w")
    assert d.state == "defended" and d.hold_buy is None and d.tests == 3


def test_fresh_zone_is_not_held():
    c = [bar(i, 110, 110.2) for i in range(25)]
    ob = OrderBlock(id=1, direction="bullish", index=2, ts=T0, high=100.6, low=99.6, displacement_end=3, known_index=3,
                    displacement=3.0, checks=[], criteria_met=3, valid=True, location=["bos"])
    r = read_zone(c, None, [ob], [], [], [], "bullish", "1w", None, None, None)
    if r is not None:
        assert r.fatigue == "fresh" and r.hold_buy is None


def _prof(vols, lo=100.0, step=1.0):
    mean = sum(vols) / len(vols)
    rows = [ProfileRow(low=lo + k * step, high=lo + (k + 1) * step, volume=v,
                       node="hvn" if v >= 1.5 * mean else "lvn" if v <= 0.5 * mean else "normal") for k, v in enumerate(vols)]
    return VolumeProfile(start_index=0, end_index=0, rows=rows, poc=lo)


def test_path_thin_corridor_vs_heavy_band():
    p = BookParams()
    thin = _prof([30, 30, 30, 2, 2, 2, 2, 2, 2, 2])  # heavy base at 100-103, nothing traded above
    assert path_read(thin, 102.5, 109, p).kind == "thin"
    heavy = _prof([10, 10, 10, 10, 10, 40, 40, 10, 10, 10])  # a heavy band at 105-107
    pr = path_read(heavy, 102.5, 109, p)
    assert pr.kind == "heavy" and pr.band == [105.0, 107.0]


def test_stop_cushion_and_thin_stop():
    assert stop_read(_prof([5, 5, 40, 40, 10, 10, 10, 10]), 100.5, 104.5).kind == "cushioned"
    assert stop_read(_prof([2, 10, 10, 10, 10, 10, 10, 10]), 100.5, 104.5).kind == "thin"
    assert stop_read(_prof([10] * 8), 100.5, 104.5).kind == "normal"


def test_read_book_notes_for_a_long_setup():
    c = bounces(100, [8])  # a long base around 106, one dip to 100
    setup = NS(direction="bullish", stop=105.0, entry=None, limit_entry=107.0, final=130.0, t1=110.0)
    b = read_book(c, setup)
    assert b is not None and b.path.kind == "thin"  # nothing ever traded up there
    assert b.stop.kind == "cushioned"  # the base sits between the stop and the buy
    by = {n.key: n.tone for n in b.notes}
    assert by["path"] == "good" and by["stop"] == "good"
    assert b.vah is not None and b.val is not None and b.val <= b.poc <= b.vah
    assert read_book(c, NS(direction="bearish", stop=1, entry=1, limit_entry=1, final=1, t1=1)) is None


def test_worn_resistance_ranks_above_a_fresh_one():
    # Two equal-rank swing highs; 110 is tested three times (resistance), 112 never.
    c = [bar(i, 100, 100.2) for i in range(10)]
    px = 100.2
    for _ in range(3):
        for _ in range(6):
            c.append(bar(len(c), px, px + 1.6, up=0.2)); px += 1.6
        c[-1] = bar(len(c) - 1, c[-1].open, 109.7, up=110 - 109.7 - 0.05)
        px = 109.7
        for _ in range(6):
            c.append(bar(len(c), px, px - 1.6)); px -= 1.6
    at = len(c) - 1
    lv = [LiqLevel(side="buy_side", level=110, scope="external", tag="Swing high", name="intermediate swing high", tf_rank=1, start_index=5),
          LiqLevel(side="buy_side", level=112, scope="external", tag="Swing high", name="intermediate swing high", tf_rank=1, start_index=5)]
    plain = rank_targets(lv, at, "bullish", 105, 100, 5)
    assert plain.final.price == 110  # nearest clean level wins without fatigue
    book = rank_targets(lv, at, "bullish", 105, 100, 5, candles=c, book=BookParams(path_weight=0))
    f = book.final
    assert f.price == 110 and f.tests >= 2 and "tested" in f.why
    worn = next(x for x in [f] + book.steps if x.price == 110)
    assert worn.score > plain.final.score


def test_value_area_grows_from_the_poc_to_70_percent():
    vol = [1, 1, 2, 10, 30, 20, 5, 1]
    a, b = value_area(vol, 4, 70)
    assert (a, b) == (4, 5)  # POC 30 + busier neighbour 20 = 50 of 70 = 71%
    assert sum(vol[a:b + 1]) >= 0.7 * sum(vol)


def test_value_migration_up_down_and_balance():
    vp, p = VolumeParams(), BookParams(migration_window=10)
    up = [bar(i, 100 + (i // 10) * 8, 100.5 + (i // 10) * 8) for i in range(20)]
    flat = [bar(i, 100, 100.5) for i in range(20)]
    down = [bar(i, 120 - (i // 10) * 8, 120.5 - (i // 10) * 8) for i in range(20)]
    assert migration(up, 19, vp, p) == "up"
    assert migration(flat, 19, vp, p) == "balance"
    assert migration(down, 19, vp, p) == "down"
    assert migration(up[:15], 14, vp, p) is None


def test_buy_on_the_poc_is_flagged_as_chop_and_a_failed_auction_is_noted():
    c = [bar(i, 100, 100.5, vol=1000) for i in range(40)]  # balance around 100
    c.append(bar(40, 100.2, 100.4, lo=3.0, vol=3000))  # wick far below value, close back inside
    c += [bar(41 + i, 100.4 + i, 101.4 + i) for i in range(5)]
    poc_buy = NS(direction="bullish", stop=96.5, entry=None, limit_entry=100.3, final=115.0, t1=106.0, sweep_index=40)
    b = read_book(c, poc_buy)
    assert b.entry_near_poc and b.tag == "Near POC, chop" and b.tone == "bad"
    assert b.failed_auction and any(n.key == "sweep" for n in b.notes)
