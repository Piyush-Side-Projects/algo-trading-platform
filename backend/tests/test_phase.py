"""Market phase (accumulation / markup / distribution / markdown) and the aggression read."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from app.analysis.phase import PhaseParams, aggression_read, analyze_phase, phase_read
from app.core.models import Candle

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def bar(i, o, c, wick=0.5, vol=1000.0, up_wick=None, lo_wick=None):
    hi = max(o, c) + (wick if up_wick is None else up_wick)
    lo = min(o, c) - (wick if lo_wick is None else lo_wick)
    return Candle(ts=T0 + timedelta(days=i), open=o, high=hi, low=lo, close=c, volume=vol)


def series(moves, start=100.0, **kw):
    out, px = [], start
    for i, m in enumerate(moves):
        out.append(bar(i, px, px + m, **kw))
        px += m
    return out


def fall_then_range():
    down = series([-2.0] * 40, start=200)
    px = down[-1].close
    rng = []
    for i in range(30):  # flat 4-point range, long lower wicks, light volume on red candles
        o, c = (px, px + 1.5) if i % 2 == 0 else (px + 1.5, px)
        rng.append(bar(40 + i, o, c, up_wick=0.3, lo_wick=1.2, vol=1500 if c > o else 600))
    return down + rng


def test_accumulation_after_a_fall():
    r = phase_read(fall_then_range(), "1d", ["ranging"] * 70)
    assert r.phase == "accumulation"
    assert r.confidence == "clear"
    assert "dips are being bought" in r.reason
    assert r.range_low < r.range_high


def test_markup_on_a_clean_rise():
    c = series([0.5] * 30 + [2.0] * 25, vol=1000)
    r = phase_read(c, "1d", ["bullish"] * len(c))
    assert r.phase == "markup"
    assert "higher highs and lows" in r.reason


def test_markdown_falls_faster_than_the_rally():
    c = series([1.0] * 40 + [-3.0] * 15, wick=0.3)
    r = phase_read(c, "1d", ["bearish"] * len(c))
    assert r.phase == "markdown"
    assert "faster than the rally" in r.reason


def test_distribution_at_the_top():
    up = series([2.0] * 40, start=100)
    px = up[-1].close
    top = []
    for i in range(30):  # small bodies, long wicks, heavier volume on red candles
        o, c = (px, px + 0.4) if i % 2 == 0 else (px + 0.4, px)
        top.append(bar(40 + i, o, c, wick=1.5, vol=800 if c > o else 1600))
    r = phase_read(up + top, "1d", ["ranging"] * 70)
    assert r.phase == "distribution"
    assert r.confidence == "clear"


def test_no_look_ahead():
    c = fall_then_range()
    a = phase_read(c[:60], "1d", ["ranging"] * 60)
    b = phase_read(c, "1d", ["ranging"] * 70)
    again = phase_read(c[:60], "1d", ["ranging"] * 60)
    assert a == again and b is not None


def test_too_few_candles():
    assert phase_read(series([1.0] * 10), "1d", None) is None


def test_aggression_buyers_paying_up():
    c = series([0.1] * 25, wick=0.5, vol=1000)
    px = c[-1].close
    for i in range(5):  # big green bodies closing at the high on double volume
        c.append(bar(25 + i, px, px + 3, up_wick=0.05, lo_wick=0.3, vol=2500))
        px += 3
    a = aggression_read(c)
    assert a.side == "buyers" and a.buyer_candles >= 4
    assert "Buyers paying up" in a.reason


def test_aggression_none_when_quiet():
    c = series([0.2, -0.2] * 20, wick=1.0)
    assert aggression_read(c).side == "none"


def test_buy_block_and_basing():
    acc = fall_then_range()
    res = analyze_phase(acc, "1d", ["ranging"] * len(acc))
    assert res.buy_block is None
    md = series([1.0] * 40 + [-3.0] * 15, wick=0.3)
    res = analyze_phase(md, "1d", ["bearish"] * len(md))
    assert res.buy_block and res.buy_block.startswith("Daily in markdown")
    assert not res.basing
    off = analyze_phase(md, "1d", ["bearish"] * len(md), PhaseParams(block_markdown=0))
    assert off.buy_block is None
    # Weekly markdown blocks a Daily that looks fine.
    w = analyze_phase(acc, "1d", ["ranging"] * len(acc), higher=("1w", md, ["bearish"] * len(md)))
    assert w.buy_block and w.buy_block.startswith("Weekly in markdown")


def test_basing_near_the_range_low():
    c = fall_then_range()
    px = c[-1].close
    c.append(bar(len(c), px + 1.5, px - 0.5, up_wick=0.2, lo_wick=0.6, vol=600))
    res = analyze_phase(c, "1d", ["ranging"] * len(c), PhaseParams(basing_low_pct=40))
    assert res.current.phase == "accumulation"
    assert res.basing


def test_scanner_uses_the_phase():
    from app.scan import scanner
    from app.analysis.phase import PhaseRead, PhaseResult

    candles = [NS(close=100.0, ts=T0), NS(close=101.0, ts=T0 + timedelta(days=1))]
    read = PhaseRead(interval="1d", phase="accumulation", confidence="clear", candles=5, since=T0, reason="Sideways.",
                     checks=[], range_high=110, range_low=99, range_pos=10, context_pos=20)
    base = NS(symbol="ABC", candles=candles, htf_trend="bullish", seven_stage=NS(current=None), ote=NS(setups=[]))
    row = scanner.classify(NS(**vars(base), phase=PhaseResult(current=read, basing=True)))
    assert row["list"] == "basing" and "Accumulating" in row["reason"] and row["phase"] == "accumulation"
    row = scanner.classify(NS(**vars(base), phase=PhaseResult(current=read, basing=True, buy_block="Weekly in markdown: falling.")))
    assert row["list"] == "universe"
    # A leftover bearish setup must not lend a basing stock its score or its zone.
    st = NS(sweep_index=0, direction="bearish", stages=[NS(stage="bias", status="pass")], passed=3, first_failed="trap", blocker="b", ote_id=None)
    row = scanner.classify(NS(**{**vars(base), "seven_stage": NS(current=st)}, phase=PhaseResult(current=read, basing=True)))
    assert row["list"] == "basing" and "passed" not in row and "zone_high" not in row
    # A forming bullish setup stays on Radar with its score, even while the stock is basing.
    st = NS(sweep_index=0, direction="bullish", stages=[NS(stage="bias", status="pass")], passed=3, first_failed="trap", blocker="b", ote_id=1)
    o = NS(id=1, zone=[95.0, 98.0], limit_entry=96.0, stop=90.0, t1=110.0, final=120.0, r_final=4.0, state="waiting", outcome="open")
    row = scanner.classify(NS(**{**vars(base), "seven_stage": NS(current=st), "ote": NS(setups=[o])}, phase=PhaseResult(current=read, basing=True)))
    assert row["list"] == "radar" and row["passed"] == 3 and row["zone_high"] == 98.0
