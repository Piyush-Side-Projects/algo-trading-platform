from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.analysis.candles import CandleParams, Pattern, analyze_candles
from app.analysis.liquidity import LiquidityParams, analyze_liquidity, auto_round_step, round_levels
from app.analysis.fvg import FvgParams, analyze_fvgs, find_fvgs
from app.analysis.orderblocks import OrderBlockParams, analyze_order_blocks
from app.analysis.resample import weekly
from app.analysis.structure import (BosParams, ChochParams, StructureParams, annotate_htf, analyze_structure, find_swings, internal_realignments, significance,
                                    spacing)
from app.core.models import Candle
from app.main import app

T0 = datetime(2026, 1, 1)


def C(i, o, h, l, c):
    return Candle(ts=T0 + timedelta(days=i), open=o, high=h, low=l, close=c, volume=1000)


def bars(ohlc):
    return [C(i, *x) for i, x in enumerate(ohlc)]


def from_closes(closes, wick=0.5):
    """Candles that open at the previous close, with fixed-size wicks."""
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append(C(i, o, max(o, c) + wick, min(o, c) - wick, c))
        prev = c
    return out


# ---------- candles ----------

def test_measures():
    a = analyze_candles(bars([(100, 110, 95, 108)]))[0]
    assert (a.body, a.upper_wick, a.lower_wick, a.range) == (8, 2, 5, 15)
    assert a.direction == "bullish" and abs(a.close_location - 13 / 15) < 1e-3


def test_single_candle_types():
    cs = bars([
        (100, 110, 100, 110),   # bullish marubozu (no wicks)
        (110, 110.2, 100, 100.1),  # bearish marubozu (body 99%)
        (100, 105, 95, 100.5),  # doji (body 5% of range)
        (100, 103.2, 90, 103),  # hammer: lower wick 10 >= 2x body 3, upper wick 0.2
        (100, 113, 99.8, 103),  # inverted hammer
    ])
    pats = [a.patterns for a in analyze_candles(cs)]
    assert pats[0] == [Pattern.BULLISH_MARUBOZU]
    assert Pattern.BEARISH_MARUBOZU in pats[1]
    assert pats[2] == [Pattern.DOJI]
    assert pats[3] == [Pattern.HAMMER]
    assert pats[4] == [Pattern.INVERTED_HAMMER]


def test_thresholds_are_configurable():
    c = bars([(100, 105, 95, 100.8)])  # body 8% of range
    assert analyze_candles(c)[0].patterns == [Pattern.DOJI]
    assert Pattern.DOJI not in analyze_candles(c, CandleParams(doji_max_body_pct=0.05))[0].patterns


def test_engulfing():
    bull = analyze_candles(bars([(105, 106, 99, 100), (99, 108, 98, 107)]))[1]
    bear = analyze_candles(bars([(100, 106, 99, 105), (106, 107, 98, 99)]))[1]
    none = analyze_candles(bars([(105, 106, 99, 100), (101, 104, 100, 103)]))[1]  # doesn't cover the body
    assert Pattern.BULLISH_ENGULFING in bull.patterns
    assert Pattern.BEARISH_ENGULFING in bear.patterns
    assert not any("engulfing" in p for p in none.patterns)


def test_checklist_has_four_answers():
    a = analyze_candles(from_closes([100, 101, 102, 101, 103, 110]))
    last = a[-1]
    assert len(last.checklist) == 4
    assert "upper third" in last.checklist[1].answer
    assert "large" in last.checklist[2].answer
    assert "No earlier candles" in a[0].checklist[0].answer


def test_context_growing_and_shrinking():
    grow = analyze_candles(from_closes([100, 101, 103, 106]))[-1].context
    shrink = analyze_candles(from_closes([100, 106, 109, 110]))[-1].context
    assert any("growing" in n for n in grow)
    assert any("shrinking" in n for n in shrink)


def test_context_long_lower_wick_after_decline():
    cs = from_closes([110, 108, 106, 104, 102, 100]) + [C(6, 100, 100.5, 94, 100.2)]
    assert any("selling exhaustion" in n for n in analyze_candles(cs)[-1].context)


# ---------- structure ----------

def test_swings_need_n_candles_each_side():
    highs = [1, 2, 5, 3, 2, 4, 6, 3, 1, 0]
    cs = [C(i, h - 0.5, h, h - 1, h - 0.5) for i, h in enumerate(highs)]
    hs = [s for s in find_swings(cs, 2) if s.kind == "high"]
    assert [s.index for s in hs] == [2, 6]
    assert hs[0].confirmed_index == 4 and hs[1].label == "HH"
    # With N=3 index 2 has only two candles on its left, so it can't qualify.
    assert [s.index for s in find_swings(cs, 3) if s.kind == "high"] == [6]


# Up leg, pullback, higher high, higher low, BOS, then a CHoCH that snaps back (a sweep)
# and a second CHoCH.
UPTREND_THEN_REVERSAL = [
    100, 102, 104, 106, 104, 102, 101, 103, 105, 108, 110, 107, 105, 104, 106, 108, 112, 114,
    111, 109, 108, 110, 112, 116, 118, 115, 112, 110, 108, 105, 103, 106, 108, 107, 104, 101, 98, 96,
]


def test_bos_choch_and_confirmed_reversal():
    # Strong CHoCH (held 3 candles -> counts as 1), then a second CHoCH that holds -> confirmed reversal.
    cs = from_closes(STRONG_CHOCH + [94, 92, 90, 93, 95, 92, 88, 86, 85], wick=0.3)
    r = analyze_structure(cs, swing_length=2, choch_to_reverse=2)
    assert ("BOS", "bullish") in [(e.kind, e.direction) for e in r.events]
    c1, c2 = [e for e in r.events if e.kind == "CHoCH"]
    assert (c1.index, c1.choch_count, c1.counted_index, c1.confirmed_reversal) == (29, 1, 32, False)
    assert (c2.index, c2.choch_count, c2.counted_index, c2.confirmed_reversal) == (37, 2, 40, True)
    # one CHoCH is only a warning; the flip happens when the second one has held its 3 candles
    assert r.trend_by_bar[39] == "bullish" and r.trend_by_bar[40] == "bearish"
    assert r.trend == "bearish" and c2.trend_after == "bearish"


def test_sweep_does_not_count_toward_reversal():
    cs = from_closes(UPTREND_THEN_REVERSAL + [95, 93, 91], wick=0.3)
    r = analyze_structure(cs, swing_length=2, choch_to_reverse=2)
    sweep, held = [e for e in r.events if e.kind == "CHoCH"]
    assert sweep.strength == "sweep" and sweep.choch_count == 0 and sweep.counted_index is None
    assert held.choch_count == 1 and not held.confirmed_reversal
    assert r.trend == "bullish" and r.choch_warnings == 1


def test_single_choch_flips_when_configured():
    cs = from_closes(STRONG_CHOCH + [94, 92, 90], wick=0.3)
    r = analyze_structure(cs, swing_length=2, choch_to_reverse=1)
    first = next(e for e in r.events if e.kind == "CHoCH")
    assert first.confirmed_reversal and r.trend_by_bar[31] == "bullish" and r.trend_by_bar[32] == "bearish"


def test_wick_alone_is_not_a_break():
    closes = [100, 102, 104, 106, 104, 102, 101, 103, 105, 108, 110, 107, 105, 104, 106, 108]
    cs = from_closes(closes, wick=0.3)
    base = analyze_structure(cs, 2)
    assert base.trend == "bullish" and not base.events
    # A candle that spikes above the 110 high but closes below it: no BOS.
    spike = cs + [C(len(cs), 108, 113, 107.5, 109.5)]
    assert not analyze_structure(spike, 2).events
    close_above = cs + [C(len(cs), 108, 113, 107.5, 111)]
    ev = analyze_structure(close_above, 2).events
    assert len(ev) == 1 and ev[0].kind == "BOS" and ev[0].level == 110.3


def test_no_lookahead():
    cs = from_closes(UPTREND_THEN_REVERSAL, wick=0.3)
    full = analyze_structure(cs, 2)
    for cut in range(5, len(cs)):
        part = analyze_structure(cs[:cut], 2)
        assert part.trend_by_bar == full.trend_by_bar[:cut]
        core = lambda evs: [(e.kind, e.direction, e.index, e.level, e.choch_count, e.confirmed_reversal, e.trend_after,
                             e.trend_bos_count) for e in evs]
        assert core([e for e in full.events if e.index < cut]) == core(part.events)
        assert [p for p in full.pullbacks if p.index < cut] == part.pullbacks


def test_ranging_when_swings_overlap():
    cs = from_closes([100, 104, 100, 96, 100, 105, 100, 95, 100, 106, 100, 94, 100], wick=0.2)
    assert analyze_structure(cs, 1).trend == "ranging"


def test_internal_realignment():
    # External uptrend; the pullback prints internal lower highs/lows (internal turns bearish once
    # two internal CHoCHs have held), then the internal layer closes back above its lower high
    # while the external trend is still up. Tight candles so the internal swings follow the closes.
    base = from_closes(UPTREND_THEN_REVERSAL[:25], wick=0.3)
    tail = [115.5, 116.8, 114.5, 115.2, 113.5, 114.2, 112.8, 113.6, 115, 116, 118, 120]
    cs = base + [C(25 + k, p, p + 0.2, p - 0.2, p) for k, p in enumerate(tail)]
    ext, inner = analyze_structure(cs, 2), analyze_structure(cs, 1)
    assert set(ext.trend_by_bar[24:]) == {"bullish"}
    assert inner.trend_by_bar[32] == "bearish"
    al = internal_realignments(ext, inner)
    assert len(al) == 1 and al[0].direction == "bullish" and al[0].index == 33


# ---------- API ----------

client = TestClient(app)


def test_analysis_api():
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["structure"]} >= {"swing_length", "choch_to_reverse"}
    assert any(p["name"] == "doji_max_body_pct" and p["default"] == 0.1 for p in specs["candle"])
    r = client.post("/api/analysis", json={"symbol": "tcs", "bars": 200,
                                          "structure": {"swing_length": 3}}).json()
    assert r["symbol"] == "TCS" and len(r["candles"]) == 200 == len(r["candle_analysis"])
    assert r["external"]["swing_length"] == 3 and r["internal"]["swing_length"] == 1
    assert r["external"]["trend"] in {"bullish", "bearish", "ranging"}


def test_analysis_api_weekly_from_daily():
    # The cockpit's HTF button charts Weekly: built from daily bars, Monday-based, no higher timeframe above it.
    r = client.post("/api/analysis", json={"symbol": "TCS", "interval": "1w", "bars": 60}).json()
    assert r["interval"] == "1w" and 0 < len(r["candles"]) <= 60 and r["htf_interval"] is None
    days = [datetime.fromisoformat(c["ts"]).astimezone(timezone(timedelta(hours=5, minutes=30))).weekday() for c in r["candles"]]
    assert set(days) == {0}


def test_analysis_api_rejects_bad_params():
    assert client.post("/api/analysis", json={"symbol": "TCS", "structure": {"swing_length": -1}}).status_code == 422
    assert client.post("/api/analysis", json={"symbol": "TCS", "interval": "7m"}).status_code == 400


# ---------- swing significance (video 8) ----------

def test_significance_levels():
    assert [significance(n) for n in (1, 2, 3, 4, 5, 10)] == ["minor", "minor", "intermediate", "intermediate", "major", "major"]
    assert significance(4, intermediate=2, major=4) == "major"


def test_swing_strength_level_move_and_clearance():
    # Peak 10 at index 6 holds 3 candles on the right before 11 takes it out; 11 is the next swing high.
    highs = [1, 2, 3, 4, 5, 6, 10, 9, 8, 7, 11, 9, 8, 7]
    cs = [C(i, h - 0.5, h, h - 1, h - 0.5) for i, h in enumerate(highs)]
    sw = find_swings(cs, 2)
    first, second = [s for s in sw if s.kind == "high"]
    low = next(s for s in sw if s.kind == "low")
    assert first.index == 6 and first.strength == 3 and first.level == "intermediate"
    assert first.move == 10 - 3  # no earlier swing low: from the lowest low of the 3 candles it holds
    assert low.index == 9 and low.price == 6
    assert second.index == 10 and second.label == "HH" and second.clearance == 1
    assert second.move == 11 - 6  # from the swing low before it
    assert second.strength == 3


def test_swing_length_defaults_by_timeframe():
    p = StructureParams()
    assert p.resolved_swing_length("1d") == 3 and p.resolved_swing_length("1h") == 2
    assert StructureParams(swing_length=4).resolved_swing_length("1d") == 4
    r = client.post("/api/analysis", json={"symbol": "TCS", "interval": "1d"}).json()
    assert r["external"]["swing_length"] == 3
    assert all(s["strength"] >= 3 and s["level"] != "minor" for s in r["external"]["swings"])
    r = client.post("/api/analysis", json={"symbol": "TCS", "interval": "1h", "bars": 100}).json()
    assert r["external"]["swing_length"] == 2


def test_spacing_widening_vs_shrinking():
    def sw(prices):
        cs = []
        for k, p in enumerate(prices):  # V-shaped peaks: each peak holds 3 candles each side
            base = p - 4
            cs += [C(len(cs) + j, 0, x, x - 1, x - 0.5) for j, x in enumerate([base, base + 1, base + 2, p, base + 2, base + 1])]
        return find_swings(cs, 2)
    assert spacing(sw([10, 12, 16]), "high") == "widening"
    assert spacing(sw([10, 14, 15]), "high") == "shrinking"
    assert spacing(sw([10, 14]), "high") == "n/a"
    assert spacing(sw([10, 14, 12]), "high") == "n/a"


def test_spacing_note_in_result():
    r = analyze_structure(from_closes(UPTREND_THEN_REVERSAL[:25], wick=0.3), 2)
    assert r.trend == "bullish" and r.spacing_highs in {"widening", "shrinking", "steady"}
    assert r.spacing_note


# ---------- CHoCH quality and confirmation (video 9) ----------

# Uptrend with two BOS, a pullback that holds the last HL (107.7), then a full-bodied high-volume
# close through it, a bounce back up to the level that fails (retest), and a lower high.
STRONG_CHOCH = UPTREND_THEN_REVERSAL[:25] + [115, 112, 110, 108, 100, 99, 98, 101, 104, 107, 103, 100, 97]


def strong_choch_candles():
    cs = from_closes(STRONG_CHOCH, wick=0.3)
    cs[29] = cs[29].model_copy(update={"volume": 5000})
    return cs


def test_pullback_that_holds_is_not_a_choch():
    r = analyze_structure(strong_choch_candles(), 2)
    pb = r.pullbacks[0]
    assert pb.index == 28 and pb.level == 107.7 and pb.trend == "bullish" and not pb.wick_through
    assert all(e.index != 28 for e in r.events)


def test_strong_choch_with_two_step_confirmation():
    r = analyze_structure(strong_choch_candles(), 2)
    e = next(e for e in r.events if e.kind == "CHoCH")
    assert (e.index, e.level, e.trend_bos_count) == (29, 107.7, 2)
    assert {k.name: k.passed for k in e.checks} == {
        "break_candle": True, "volume": True, "trend_maturity": True, "held_beyond": True}
    assert e.strength == "strong" and e.strength_score == 4
    assert e.opposing_swing_index == 34  # the lower high at 107
    assert e.retest_index == 34  # that bounce reached the broken level and closed below it
    assert e.confirmation == "confirmed" and e.confirmed_index == 36  # the lower high is known 2 candles later


def test_choch_quality_thresholds_are_configurable():
    r = analyze_structure(strong_choch_candles(), 2, choch=ChochParams(volume_ratio=10, mature_bos=5))
    e = next(e for e in r.events if e.kind == "CHoCH")
    assert e.strength_score == 2 and e.strength == "weak"


def test_snap_back_marks_a_sweep_and_fails_confirmation():
    r = analyze_structure(from_closes(UPTREND_THEN_REVERSAL, wick=0.3), 2)
    e = next(e for e in r.events if e.kind == "CHoCH")
    assert e.index == 29 and e.strength == "sweep"  # closed back above 107.7 three candles later
    assert e.confirmation == "failed" and e.failed_index == 32


def test_choch_pending_until_snapback_window_passes():
    cs = strong_choch_candles()[:31]  # only one candle after the break
    e = next(e for e in analyze_structure(cs, 2).events if e.kind == "CHoCH")
    assert e.strength == "pending" and e.confirmation == "awaiting"
    held = next(k for k in e.checks if k.name == "held_beyond")
    assert held.passed is None


def test_analysis_api_has_choch_params():
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["choch"]} >= {"volume_ratio", "snapback_candles", "strong_score"}
    r = client.post("/api/analysis", json={"symbol": "INFY", "choch": {"snapback_candles": 2}})
    assert r.status_code == 200
    for e in r.json()["external"]["events"]:
        assert e["strength"] is not None
        assert (e["confirmation"] is not None) == (e["kind"] == "CHoCH")
        assert (e["retest_status"] is not None) == (e["kind"] == "BOS")


# ---------- BOS quality, retest entry and HTF alignment (video 10) ----------

def test_strong_bos_with_clean_pullback_and_retest():
    cs = from_closes(UPTREND_THEN_REVERSAL[:25], wick=0.3)
    bos = next(e for e in analyze_structure(cs, 2).events if e.kind == "BOS")
    assert (bos.index, bos.level) == (16, 110.3)
    assert {k.name: k.passed for k in bos.checks} == {"break_candle": True, "volume": False, "clean_pullback": True}
    assert bos.strength == "strong" and bos.strength_score == 2
    assert bos.retest_status == "retest_held" and bos.retest_index == 18  # dipped back to 110.3 and held
    cs[16] = cs[16].model_copy(update={"volume": 5000})
    assert next(e for e in analyze_structure(cs, 2).events if e.kind == "BOS").strength_score == 3


def test_choppy_pullback_makes_a_weak_bos():
    grind = [111, 111.8, 110.5, 111.5, 110.8, 111.3, 110.9, 111.2, 111, 116]
    cs = from_closes(UPTREND_THEN_REVERSAL[:18] + grind, wick=0.3)
    bos = [e for e in analyze_structure(cs, 2).events if e.kind == "BOS"][-1]
    assert bos.index == 27 and bos.level == 114.3
    clean = next(k for k in bos.checks if k.name == "clean_pullback")
    assert clean.passed is False
    assert bos.strength == "weak"
    assert analyze_structure(cs, 2, bos=BosParams(clean_efficiency=0, max_linger=50)).events[-1].strength == "strong"


def test_bos_retest_failed_and_no_retest():
    failed = from_closes(UPTREND_THEN_REVERSAL[:25] + [117, 116, 113], wick=0.3)
    e = [e for e in analyze_structure(failed, 2).events if e.kind == "BOS"][-1]
    assert e.index == 23 and e.retest_status == "failed" and e.failed_index == 27
    ran = from_closes(UPTREND_THEN_REVERSAL[:25] + [117, 116, 117.5, 119, 121], wick=0.3)
    evs = [e for e in analyze_structure(ran, 2).events if e.kind == "BOS"]
    assert evs[1].index == 23 and evs[1].retest_status == "no_retest"  # next BOS came first
    assert evs[-1].retest_status == "awaiting"


def test_htf_alignment_flag_uses_closed_htf_candles_only():
    cs = from_closes(UPTREND_THEN_REVERSAL[:25], wick=0.3)
    r = analyze_structure(cs, 2)
    htf = analyze_structure(cs, 2)
    annotate_htf(r, htf, cs, timedelta(days=1))
    bos = next(e for e in r.events if e.kind == "BOS")
    assert bos.htf_trend == htf.trend_by_bar[bos.index - 1]  # the HTF candle at the same time hasn't closed
    assert bos.htf_alignment == "aligned"
    bear = analyze_structure(from_closes(list(reversed(UPTREND_THEN_REVERSAL[:25])), wick=0.3), 2)
    annotate_htf(r, bear, cs, timedelta(days=1))
    assert {e.htf_alignment for e in r.events if e.htf_trend == "bearish"} <= {"against"}


def test_weekly_resample():
    monday = datetime(2026, 1, 4, 18, 30, tzinfo=timezone.utc)  # Mon 5 Jan 2026 00:00 IST
    daily = [Candle(ts=monday + timedelta(days=i), open=100 + i, high=101 + i, low=99 + i, close=100.5 + i, volume=10)
             for i in range(14)]
    w = weekly(daily)
    assert len(w) == 2
    assert (w[0].open, w[0].high, w[0].low, w[0].close, w[0].volume) == (100, 107, 99, 106.5, 70)


def test_analysis_api_htf():
    r = client.post("/api/analysis", json={"symbol": "TCS", "interval": "1d"}).json()
    assert r["htf_interval"] == "1w" and r["htf_trend"] in {"bullish", "bearish", "ranging"}
    assert any(e["htf_alignment"] for e in r["external"]["events"])
    off = client.post("/api/analysis", json={"symbol": "TCS", "interval": "1h", "htf": "off"}).json()
    assert off["htf_interval"] is None and all(e["htf_alignment"] is None for e in off["external"]["events"])
    assert client.post("/api/analysis", json={"symbol": "TCS", "htf": "3h"}).status_code == 400
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["bos"]} == {"clean_efficiency", "max_linger", "strong_score"}


# ---------- liquidity pools and sweeps (video 11) ----------

def ladder(highs, sweep_at=None, sweep=None):
    """Tight candles: high as given, open 1.5 below, close 1 below, low 2 below."""
    out = []
    for i, h in enumerate(highs):
        out.append(C(i, *sweep) if i == sweep_at else C(i, h - 1.5, h, h - 2, h - 1))
    return out


EQH = [102, 104, 106, 108, 110, 108, 106, 104, 103, 105, 107, 108.5, 110.05, 108, 106, 105, 104, 0, 107, 106, 105]


def test_equal_highs_merge_into_one_pool():
    cs = ladder(EQH[:17])
    sw = find_swings(cs, 2)
    liq = analyze_liquidity(cs, sw)
    eq = [p for p in liq.pools if p.kind == "equal"]
    assert len(eq) == 1 and eq[0].side == "buy_side" and eq[0].touches == 2
    assert eq[0].level == 110.05 and eq[0].swing_indexes == [4, 12] and eq[0].start_index == 14
    first = next(p for p in liq.pools if p.swing_indexes == [4])
    assert first.status == "merged" and first.merged_into == eq[0].id
    # with a tighter tolerance the two highs stay separate
    tight = analyze_liquidity(cs, sw, LiquidityParams(equal_tolerance_pct=0.01))
    assert not any(p.kind == "equal" for p in tight.pools)


def test_sweep_of_equal_highs_held():
    cs = ladder(EQH, sweep_at=17, sweep=(109.5, 111, 107.8, 108))  # long upper wick, closes near the low
    liq = analyze_liquidity(cs, find_swings(cs, 2))
    s = liq.sweeps[0]
    assert (s.index, s.side, s.direction, s.pool_kind, s.level, s.touches) == (17, "buy_side", "bearish", "equal", 110.05, 2)
    assert s.status == "held" and s.resolved_index == 20
    assert next(p for p in liq.pools if p.id == s.pool_id).status == "swept"


def test_tapped_broken_and_broke_through():
    weak = ladder(EQH, sweep_at=17, sweep=(108, 110.5, 107.5, 109.8))  # closed back below, weak close
    assert analyze_liquidity(weak, find_swings(weak, 2)).sweeps == []
    pool = [p for p in analyze_liquidity(weak, find_swings(weak, 2)).pools if p.kind == "equal"][0]
    assert pool.status == "tapped"
    run = ladder(EQH, sweep_at=17, sweep=(108, 112, 107.8, 111.5))  # closed above: orders run
    assert [p for p in analyze_liquidity(run, find_swings(run, 2)).pools if p.kind == "equal"][0].status == "broken"
    fail = ladder(EQH[:18] + [111.5, 112, 113], sweep_at=17, sweep=(109.5, 111, 107.8, 108))
    s = analyze_liquidity(fail, find_swings(fail, 2)).sweeps[0]
    assert s.status == "broke_through" and s.resolved_index == 18


def test_sell_side_sweep_and_thresholds():
    mirror = [C(i, 300 - (h - 1.5), 300 - (h - 2), 300 - h, 300 - (h - 1)) for i, h in enumerate(EQH)]
    mirror[17] = C(17, 300 - 109.5, 300 - 107.8, 300 - 111, 300 - 108)
    liq = analyze_liquidity(mirror, find_swings(mirror, 2))
    assert liq.sweeps[0].side == "sell_side" and liq.sweeps[0].direction == "bullish"
    strict = analyze_liquidity(mirror, find_swings(mirror, 2), LiquidityParams(sweep_wick_pct=0.9))
    assert strict.sweeps == []


def test_pools_only_exist_after_their_swing_is_confirmed():
    cs = ladder(EQH, sweep_at=17, sweep=(109.5, 111, 107.8, 108))
    sw = find_swings(cs, 2)
    for p in analyze_liquidity(cs, sw).pools:
        assert p.start_index >= max(s.confirmed_index for s in sw if s.index in p.swing_indexes)


def test_round_levels():
    assert [auto_round_step(x) for x in (50, 250, 800, 2500, 12000, 40000)] == [5, 10, 50, 100, 500, 1000]
    lv = round_levels(2537.4, 100, 2)
    assert [r.price for r in lv] == [2400, 2500, 2600, 2700]
    assert [r.side for r in lv] == ["below", "below", "above", "above"]


def test_analysis_api_liquidity():
    r = client.post("/api/analysis", json={"symbol": "TCS", "liquidity": {"round_step": 25, "round_count": 2}}).json()
    liq = r["liquidity"]
    assert liq["round_step"] == 25 and len(liq["round_levels"]) == 4
    assert all(p["side"] in {"buy_side", "sell_side"} for p in liq["pools"])
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["liquidity"]} >= {"equal_tolerance_pct", "sweep_wick_pct", "round_step"}


# ---------- order blocks (video 12) ----------

def ob_candles(touch=None, after=None, leg_volume=3000):
    """Flat base, a bearish OB candle (index 10, zone 99.2-100.8), a two-candle bullish
    displacement leaving a gap, a drift higher, then an optional return to the zone."""
    cs = [C(i, 100, 100.5, 99.5, 100.2) for i in range(10)]
    cs.append(C(10, 100.5, 100.8, 99.2, 99.5))  # OB: last bearish candle
    cs.append(C(11, 99.5, 101.7, 99.4, 101.5))  # displacement 1
    cs.append(C(12, 101.5, 103.7, 101.3, 103.5))  # displacement 2 (low 101.3 > OB high 100.8: FVG)
    cs[11] = cs[11].model_copy(update={"volume": leg_volume})
    cs[12] = cs[12].model_copy(update={"volume": leg_volume})
    cs += [C(13 + k, 103.5 - k * 0.5, 104 - k * 0.5, 102.8 - k * 0.5, 103 - k * 0.5) for k in range(3)]
    if touch:
        cs.append(C(len(cs), *touch))
    for a in after or []:
        cs.append(C(len(cs), *a))
    return cs


def run_ob(cs, **kw):
    return analyze_order_blocks(cs, find_swings(cs, 2), [], [], ["ranging"] * len(cs), OrderBlockParams(**kw))


def test_bullish_order_block_detected_and_valid():
    obs = run_ob(ob_candles())
    ob = next(o for o in obs if o.index == 10)
    assert ob.direction == "bullish" and (ob.low, ob.high) == (99.2, 100.8)
    assert ob.known_index == 12 and ob.displacement_end == 12
    assert {c.name: c.passed for c in ob.checks} == {"displacement": True, "imbalance": True, "location": True}
    assert ob.valid and ob.fvg == (100.8, 101.3) and "at a prior swing low" in ob.location
    assert ob.status == "untouched"


def test_order_block_needs_displacement_and_volume():
    assert not any(o.index == 10 for o in run_ob(ob_candles(), displacement_ratio=10))
    weak = next(o for o in run_ob(ob_candles(leg_volume=1000)) if o.index == 10)
    assert weak.criteria_met == 2 and not weak.valid
    assert next(o for o in run_ob(ob_candles(leg_volume=1000), min_criteria=2) if o.index == 10).valid


def test_mitigation_held_with_wick_and_close_away():
    ob = next(o for o in run_ob(ob_candles(touch=(101.8, 102, 100.4, 101.6))) if o.index == 10)
    assert ob.status == "held" and ob.reaction == "wick_close_away" and ob.touch_index == 16
    assert {c.name: c.passed for c in ob.interpretation} == {"location": True, "structure": False, "reaction": True}
    assert ob.interpretation_score == 2  # chart trend is ranging, so structure doesn't agree


def test_mitigation_slow_and_invalidated():
    slow = next(o for o in run_ob(ob_candles(touch=(101.8, 102, 100.2, 100.6), after=[(100.6, 101.5, 100.5, 101.3)]))
                if o.index == 10)
    assert slow.status == "held" and slow.reaction == "slow" and slow.reaction_index == 17
    dead = next(o for o in run_ob(ob_candles(touch=(101.8, 102, 98.5, 98.9))) if o.index == 10)
    assert dead.status == "invalidated" and dead.invalidated_index == 16
    # a wick below the low that closes back inside is not an invalidation
    wick = next(o for o in run_ob(ob_candles(touch=(101.8, 102, 98.8, 99.6))) if o.index == 10)
    assert wick.status == "mitigating"


def test_order_block_htf_alignment():
    cs = ob_candles(touch=(101.8, 102, 100.4, 101.6))
    obs = analyze_order_blocks(cs, find_swings(cs, 2), [], [], ["ranging"] * len(cs), OrderBlockParams(),
                               htf_trend_at=lambda ts: "bullish")
    ob = next(o for o in obs if o.index == 10)
    assert ob.htf_alignment == "aligned" and ob.interpretation_score == 3


def test_analysis_api_order_blocks():
    r = client.post("/api/analysis", json={"symbol": "RELIANCE", "order_blocks": {"min_criteria": 2}}).json()
    for ob in r["order_blocks"]:
        assert ob["low"] <= ob["high"] and ob["known_index"] > ob["index"]
        assert ob["valid"] == (ob["criteria_met"] >= 2)
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["order_blocks"]} >= {"displacement_ratio", "volume_ratio", "min_criteria"}


# ---------- fair value gaps (video 13) ----------

def gap_at(gaps, index):
    return next(g for g in gaps if g.index == index)


def test_fvg_detection_zone_and_strength():
    cs = ob_candles()
    g = gap_at(analyze_fvgs(cs, "1d", [], ["ranging"] * len(cs)), 11)
    assert g.direction == "bullish" and (g.bottom, g.top) == (100.8, 101.3) and g.known_index == 12
    assert {c.name: c.passed for c in g.checks} == {
        "displacement": True, "timeframe": True, "context": False, "freshness": True}
    assert g.strength == "strong" and g.status == "fresh"
    hourly = gap_at(analyze_fvgs(cs, "1h", [], ["ranging"] * len(cs)), 11)
    assert hourly.strength_score == 2 and hourly.strength == "weak"  # 1h is below the 4H timeframe weight
    aligned = gap_at(analyze_fvgs(cs, "1d", [], ["ranging"] * len(cs), htf_trend_at=lambda ts: "bullish"), 11)
    assert aligned.htf_alignment == "aligned" and not next(c for c in aligned.checks if c.name == "context").passed  # no BOS


def test_fvg_size_filter_and_bearish():
    cs = ob_candles()
    assert not any(g.index == 11 for g in find_fvgs(cs, FvgParams(min_size_ratio=1)))
    mirror = [C(i, 300 - c.open, 300 - c.low, 300 - c.high, 300 - c.close) for i, c in enumerate(cs)]
    g = gap_at(find_fvgs(mirror), 11)
    assert g.direction == "bearish" and (g.bottom, g.top) == (198.7, 199.2)


def test_fvg_mitigation_partial_and_invalidation():
    def status(touch, after=None):
        cs = ob_candles(touch=touch, after=after)
        return gap_at(analyze_fvgs(cs, "1d", [], ["ranging"] * len(cs)), 11)
    m = status((101.8, 102, 101.0, 101.6))
    assert m.status == "mitigated" and m.reaction == "close_away" and m.touch_index == 16 and m.depth == 0.6
    p = status((101.8, 102, 101.1, 101.2), after=[(101.5, 102, 101.4, 101.9)])
    assert p.status == "partial" and not next(c for c in p.checks if c.name == "freshness").passed
    assert p.strength == "weak"  # downgraded from strong once it was entered without a reaction
    x = status((101.8, 102, 100.5, 100.6))
    assert x.status == "invalidated" and x.invalidated_index == 16


def test_order_block_and_fvg_confluence():
    cs = ob_candles()
    gaps = analyze_fvgs(cs, "1d", [], ["ranging"] * len(cs))
    obs = analyze_order_blocks(cs, find_swings(cs, 2), [], [], ["ranging"] * len(cs), OrderBlockParams(), fvgs=gaps)
    ob = next(o for o in obs if o.index == 10)
    g = gap_at(gaps, 11)
    assert g.id in ob.fvg_ids and g.ob_id == ob.id
    # the OB imbalance criterion uses the same size filter
    small = analyze_fvgs(cs, "1d", [], ["ranging"] * len(cs), FvgParams(min_size_ratio=5))
    weak = next(o for o in analyze_order_blocks(cs, find_swings(cs, 2), [], [], ["ranging"] * len(cs),
                                                 OrderBlockParams(), fvgs=small) if o.index == 10)
    assert not next(c for c in weak.checks if c.name == "imbalance").passed


def test_analysis_api_fvgs():
    r = client.post("/api/analysis", json={"symbol": "RELIANCE", "fvg": {"min_size_ratio": 0.5}}).json()
    assert all(g["size_ratio"] >= 0.5 and g["bottom"] < g["top"] for g in r["fvgs"])
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["fvg"]} >= {"min_size_ratio", "displacement_ratio", "min_timeframe_minutes"}


# ---------- volume (video 14) ----------

from app.analysis.volume import (VolumeParams, analyze_volume, classify_candles, tag_event, tag_fvg, tag_sweep,
                                 volume_profile)


def with_volume(cs, vols):
    return [c.model_copy(update={"volume": v}) for c, v in zip(cs, vols)]


def test_four_price_volume_combinations_in_uptrend():
    cs = with_volume(from_closes([100, 101, 102, 103, 104, 106, 107, 106]), [1000, 1000, 1000, 1000, 1000, 2000, 500, 500])
    p = VolumeParams(lookback=4)
    v = classify_candles(cs, ["bullish"] * len(cs), p)
    assert (v[5].combo, v[5].signal, v[5].alignment) == ("up_up", "continuation", "aligned")
    assert (v[6].combo, v[6].signal, v[6].alignment) == ("up_down", "exhaustion_warning", "diverging")
    assert (v[7].combo, v[7].signal, v[7].alignment) == ("down_down", "healthy_pullback", "aligned")
    assert v[3].combo is None and v[3].level == "average"  # volume at the average: no read


def test_combinations_mirror_in_downtrend_and_ranging_has_no_trend_label():
    cs = with_volume(from_closes([110, 109, 108, 107, 106, 104, 105]), [1000] * 5 + [2000, 400])
    p = VolumeParams(lookback=4)
    v = classify_candles(cs, ["bearish"] * len(cs), p)
    assert (v[5].combo, v[5].signal) == ("down_up", "continuation")
    assert (v[6].combo, v[6].signal) == ("up_down", "healthy_pullback")
    r = classify_candles(cs, ["ranging"] * len(cs), p)
    assert r[5].combo == "down_up" and r[5].signal is None and r[5].alignment is None


def test_key_candle_tags_confirm_or_question():
    cs = strong_choch_candles()
    s = analyze_structure(cs, 2, 2)
    ev = s.events[-1]
    p = VolumeParams(lookback=10)
    hi = with_volume(cs, [1000] * ev.index + [3000] + [1000] * (len(cs) - ev.index - 1))
    lo = with_volume(cs, [1000] * ev.index + [300] + [1000] * (len(cs) - ev.index - 1))
    assert tag_event(hi, ev, p).verdict == "confirms"
    assert tag_event(lo, ev, p).verdict == "questions"
    assert tag_event(with_volume(cs, [1000] * len(cs)), ev, p).verdict == "neutral"


def test_sweep_volume_needs_very_high_volume_and_recovery():
    cs = ladder(EQH, 17, (107, 111, 106.5, 107.5))
    sw = analyze_liquidity(cs, find_swings(cs, 2), LiquidityParams()).sweeps[0]
    p = VolumeParams(lookback=10)
    vols = lambda v: [1000] * 17 + [v] + [1000] * (len(cs) - 18)
    assert tag_sweep(with_volume(cs, vols(2000)), sw, p).verdict == "confirms"
    assert tag_sweep(with_volume(cs, vols(1300)), sw, p).verdict == "neutral"  # high but not 'very high'
    assert tag_sweep(with_volume(cs, vols(500)), sw, p).verdict == "questions"
    assert tag_sweep(with_volume(cs, vols(2000)), sw.model_copy(update={"status": "broke_through"}), p).verdict == "questions"


def test_fvg_displacement_volume_tag():
    cs = from_closes([100, 100.5, 100, 100.5, 100, 100.5, 100, 100.5, 100, 100.5, 100, 106, 106.5, 107])
    g = find_fvgs(cs)[0]
    vols = [1000] * len(cs); vols[g.index] = 2500
    assert tag_fvg(with_volume(cs, vols), g, VolumeParams(lookback=10)).verdict == "confirms"


def test_volume_profile_nodes_and_range():
    # 10 candles trading 100-102 (heavy), then one fast candle through 102-110 (thin).
    cs = [C(i, 101, 102, 100, 101) for i in range(10)] + [C(10, 102, 110, 102, 110)]
    prof = volume_profile(cs, VolumeParams(profile_bins=10))
    assert prof.rows[0].node == "hvn" and prof.rows[-1].node == "lvn"
    assert 100 <= prof.poc <= 102
    assert abs(sum(r.volume for r in prof.rows) - 11000) < 1
    part = volume_profile(cs, VolumeParams(profile_bins=10), start=10, end=10)
    assert part.rows[0].low == 102 and part.start_index == 10


def test_volume_summary_and_no_standalone_signals():
    cs = strong_choch_candles()
    s = analyze_structure(cs, 2, 2)
    r = analyze_volume(cs, s.events, [], [], s.trend_by_bar, s.trend)
    assert len(r.key_candles) == len(s.events)  # one read per structural candle, nothing extra
    assert all(e.volume is not None for e in s.events)
    assert r.summary.key.index == s.events[-1].index and len(r.summary.steps) == 3
    empty = analyze_volume(cs, [], [], [], s.trend_by_bar, s.trend)
    assert empty.key_candles == [] and empty.summary.overall == "no_key_candle"


def test_analysis_api_volume():
    r = client.post("/api/analysis", json={"symbol": "TCS", "volume": {"profile_bins": 30}}).json()
    v = r["volume"]
    assert len(v["profile"]["rows"]) == 30 and len(v["candles"]) == len(r["candles"])
    assert all(e["volume"]["verdict"] in ("confirms", "questions", "neutral") for e in r["external"]["events"])
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["volume"]} >= {"lookback", "high_ratio", "low_ratio", "hvn_ratio", "lvn_ratio"}


# ---------- sessions (video 15, NSE) ----------

from app.analysis.sessions import IST, SessionParams, analyze_sessions, day_ranges, segment_of, segments
from app.analysis.structure import Swing


def day_bars(day, rows, step=5):
    """rows of (o, h, l, c) as 5-minute bars from 9:15 IST on the given day (datetime.date)."""
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Candle(ts=start + timedelta(minutes=step * k), open=o, high=h, low=l, close=c, volume=1000)
            for k, (o, h, l, c) in enumerate(rows)]


D1, D2 = datetime(2026, 12, 14).date(), datetime(2026, 12, 15).date()
FLAT = (100, 100.5, 99.5, 100)


def test_session_segments_in_ist():
    segs = segments(SessionParams())
    at = lambda h, m: segment_of(datetime(2026, 12, 15, h, m, tzinfo=IST), segs)
    assert [at(9, 15), at(10, 20), at(12, 0), at(13, 45), at(15, 25), at(15, 30)] == ["opening", "morning", "lull", "afternoon", "closing", None]
    lull = next(s for s in segs if s.key == "lull")
    assert not lull.breakouts and not lull.range_sweeps
    assert segment_of(datetime(2026, 12, 15, 6, 30, tzinfo=timezone.utc), segs) == "lull"  # 12:00 IST


def test_opening_range_and_previous_day_range():
    rows = [(100, 101, 99, 100), (100, 102, 99.5, 101), (101, 101.5, 98, 99)] + [FLAT] * 10
    cs = day_bars(D1, [FLAT] * 5 + [(100, 104, 97, 100)]) + day_bars(D2, rows)
    rs = day_ranges(cs, 5, SessionParams())
    orr = [r for r in rs if r.kind == "opening_range" and r.day == D2][0]
    assert (orr.high, orr.low, orr.known_index) == (102, 98, 9)  # first 15 min = three 5m bars
    pd = [r for r in rs if r.kind == "prev_day"][0]
    assert (pd.day, pd.high, pd.low) == (D2, 104, 97)
    assert not [r for r in day_ranges(cs, 60, SessionParams()) if r.kind == "opening_range"]  # 1h too coarse


def test_opening_range_sweep_setup_with_risk_reward():
    rng = [(100, 101, 99, 100)] * 3  # opening range 99-101
    after = [FLAT, (100, 101.2, 100, 101.1), (101.1, 101.15, 100.4, 100.6)] + [(100.6, 100.7, 99.5, 99.6), (99.6, 99.7, 98.8, 99)] + [FLAT] * 3
    cs = day_bars(D2, rng + after)
    r = analyze_sessions(cs, 5, [], SessionParams(use_prev_day=0))
    s = r.setups[0]
    assert (s.side, s.direction, s.sweep_index, s.entry_index, s.entry) == ("high", "bearish", 4, 5, 100.6)
    assert s.extreme == 101.2 and abs(s.stop - 101.2 * 1.0005) < 0.01 and s.target == 99
    assert abs(s.rr - (100.6 - 99) / (s.stop - 100.6)) < 0.01 and s.meets_rr
    assert s.outcome == "target" and s.segment == "opening"


def test_acceptance_beyond_range_is_not_a_sweep_and_window_ends():
    rng = [(100, 101, 99, 100)] * 3
    breakout = [(100, 102, 100, 101.8), (101.8, 103, 101.6, 102.8), (102.8, 104, 102.5, 103.5), (103.5, 104, 103, 103.8)]
    assert analyze_sessions(day_bars(D2, rng + breakout), 5, [], SessionParams(use_prev_day=0)).setups == []
    late = day_bars(D2, rng + [FLAT] * 40 + [(100, 101.8, 100, 100.5)] + [FLAT] * 3)  # sweep at 12:50, after setup_until
    assert analyze_sessions(late, 5, [], SessionParams(use_prev_day=0)).setups == []
    assert analyze_sessions(late, 5, [], SessionParams(use_prev_day=0, setup_until=1400)).setups


def test_long_setup_next_structural_target_and_stop_out():
    cs = day_bars(D1, [FLAT] * 4) + day_bars(D2, [FLAT, (100, 100.2, 99, 99.1), (99.1, 99.8, 99, 99.7), (99.7, 99.8, 98.5, 98.6)] + [FLAT] * 2)
    swing = Swing(index=0, ts=cs[0].ts, kind="high", price=103, confirmed_index=1, strength=2, level="minor", move=1, move_pct=1)
    r = analyze_sessions(cs, 5, [swing], SessionParams())
    pd = [s for s in r.setups if s.range_kind == "prev_day"][0]
    assert (pd.side, pd.direction, pd.target, pd.next_target) == ("low", "bullish", 100.5, 103)
    assert pd.next_rr > pd.rr and pd.outcome == "stopped" and pd.result_r == -1


def test_sessions_only_intraday_and_api():
    assert not analyze_sessions(from_closes([1, 2, 3]), 1440, []).available
    r = client.post("/api/analysis", json={"symbol": "TCS", "interval": "5m", "bars": 300, "sessions": {"opening_range_minutes": 30}}).json()["sessions"]
    assert r["available"] and r["current"]["key"] in ("closing", "afternoon")
    assert all(x["known_index"] > x["start_index"] for x in r["ranges"] if x["kind"] == "opening_range")
    assert client.post("/api/analysis", json={"symbol": "TCS", "interval": "1d"}).json()["sessions"]["available"] is False
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["sessions"]} >= {"opening_range_minutes", "setup_until", "min_rr", "lull_start"}


# ---------- multi-timeframe (video 16) ----------

from app.analysis.mtf import MtfParams, Zone, find_setups, ratio_check, resample
from app.analysis.pipeline import AnalysisRequest, build_analysis


def hourly(day, rows):
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Candle(ts=start + timedelta(hours=k), open=o, high=h, low=l, close=c, volume=1000)
            for k, (o, h, l, c) in enumerate(rows)]


def test_nse_four_hour_blocks_and_daily():
    rows = [(100, 101, 99, 100), (100, 103, 99, 102), (102, 102, 98, 99), (99, 100, 97, 98),
            (98, 99, 96, 97), (97, 105, 97, 104), (104, 104, 101, 103)]
    base = hourly(D2, rows)  # 9:15 ... 15:15
    four = resample(base, "4h")
    assert len(four.candles) == 2
    a, b = four.candles
    assert (a.open, a.high, a.low, a.close, a.volume) == (100, 103, 97, 98, 4000)
    assert (b.open, b.high, b.low, b.close) == (98, 105, 96, 103)
    assert [e.astimezone(IST).strftime("%H:%M") for e in four.ends] == ["13:15", "15:30"]
    assert [len(x) for x in [resample(base, "4h", 1215).candles]] == [2]
    early = resample(base, "4h", 1215)
    assert early.candles[0].close == 99 and early.ends[0].astimezone(IST).strftime("%H:%M") == "12:15"
    d = resample(base, "1d")
    assert len(d.candles) == 1 and d.candles[0].high == 105 and d.ends[0].astimezone(IST).strftime("%H:%M") == "15:30"


def test_tier_ratio_check_on_nse_hours():
    base = []
    day = D1
    while len(base) < 7 * 15:
        if day.weekday() < 5:
            base += hourly(day, [FLAT] * 7)
        day += timedelta(days=1)
    p = MtfParams()
    r = ratio_check(resample(base, "1d"), resample(base, "4h"), p)
    assert r.ratio == 2 and not r.ok  # NSE Daily = only two 4H blocks
    assert ratio_check(resample(base, "1w"), resample(base, "1d"), p).ratio == 5


def _flat_tier(interval, candles):
    tc = resample(candles, interval)
    return build_analysis("T", interval, tc.candles, AnalysisRequest(symbol="T")), tc


def _mtf_fixture(trend_h=None, trend_m=None):
    days = [D1 + timedelta(days=k) for k in range(0, 3)]
    base = [c for d in days for c in hourly(d, [FLAT] * 7)]
    # day 4: dips into the zone 97-99, then a rejection candle closing near its high
    d4 = D1 + timedelta(days=3)
    base += hourly(d4, [FLAT, (100, 100, 98, 98.5), (98.5, 99, 97.5, 98.2), (98.2, 100.2, 98.1, 100.1), FLAT, FLAT, FLAT])
    h, hc = _flat_tier("1d", base)
    m, mc = _flat_tier("4h", base)
    lo, lc = _flat_tier("1h", base)
    if trend_h:
        h.external.trend_by_bar = [trend_h] * len(hc.candles)
    if trend_m:
        m.external.trend_by_bar = [trend_m] * len(mc.candles)
    zone = Zone(id=0, tier="medium", kind="OB", direction="bullish", top=99, bottom=97, ts=base[0].ts, known_ts=mc.ends[0])
    return lo, lc, h, hc, m, mc, [zone]


def test_lower_tier_entry_needs_zone_and_rejection():
    lo, lc, h, hc, m, mc, zs = _mtf_fixture("bullish", "bullish")
    s = find_setups(lo, lc, h, hc, m, mc, zs, MtfParams())[0]
    assert (s.touch_index, s.entry_index, s.confirmation, s.entry) == (22, 24, "rejection candle", 100.1)
    assert abs(s.stop - 97 * 0.9995) < 0.01  # below the zone, not the 97.5 wick
    assert (s.score, s.alignment, s.status) == (3, "aligned", "taken")


def test_alignment_score_skips_and_warns_against():
    args = _mtf_fixture("bearish", "bearish")
    s = find_setups(*args, MtfParams())[0]
    assert (s.score, s.alignment, s.status) == (1, "against", "skipped") and "Warning" in s.note
    s2 = find_setups(*_mtf_fixture("bullish", "ranging"), MtfParams())[0]
    assert (s2.score, s2.alignment, s2.status) == (2, "partial", "skipped")
    s3 = find_setups(*args, MtfParams(require_alignment=0))[0]
    assert s3.status == "taken"


def test_zone_closed_through_or_not_reached_gives_no_entry():
    lo, lc, h, hc, m, mc, zs = _mtf_fixture("bullish", "bullish")
    far = [zs[0].model_copy(update={"top": 90, "bottom": 88})]
    assert find_setups(lo, lc, h, hc, m, mc, far, MtfParams()) == []
    tight = [zs[0].model_copy(update={"top": 99, "bottom": 98.95})]  # closes below the zone first
    assert find_setups(lo, lc, h, hc, m, mc, tight, MtfParams()) == []


def test_mtf_api_presets_and_validation():
    r = client.post("/api/mtf", json={"symbol": "TCS", "preset": "intraday", "lower": "15m", "bars": 200}).json()
    assert r["tiers"] == ["1d", "4h", "15m"] and "two session blocks" in r["four_hour_note"]
    assert len(r["lower"]["candles"]) == 200 and len(r["ratios"]) == 2
    assert all(s["status"] in ("taken", "skipped") and 0 <= s["score"] <= 3 for s in r["setups"])
    sw = client.post("/api/mtf", json={"symbol": "TCS", "preset": "swing"}).json()
    assert sw["tiers"] == ["1w", "1d", "4h"] and sw["ratios"][0]["ratio"] == 5
    assert client.post("/api/mtf", json={"symbol": "TCS", "preset": "scalp", "lower": "1h"}).status_code == 400
    assert client.post("/api/mtf", json={"symbol": "TCS", "preset": "custom", "tiers": ["1h", "1d", "15m"]}).status_code == 400
    c = client.post("/api/mtf", json={"symbol": "TCS", "preset": "custom", "tiers": ["1d", "1h", "15m"]}).json()
    assert c["four_hour_note"] == "" and c["ratios"][1]["ok"]
    assert {p["name"] for p in client.get("/api/analysis/params").json()["mtf"]} >= {"four_hour_split", "min_rr", "confirm_window"}


def test_mtf_defaults_to_swing():
    r = client.post("/api/mtf", json={"symbol": "INFY"}).json()
    assert r["preset"] == "swing" and r["tiers"] == ["1w", "1d", "4h"]


# ---------- order flow (video 17) ----------

from app.analysis.orderblocks import OrderBlock
from app.analysis.orderflow import OrderFlowParams, analyze_order_flow, find_absorptions, key_levels, read_candles
from app.analysis.volume import VolumeParams as _VP


def vol_bars(rows):
    """rows of (o, h, l, c, volume)."""
    return [Candle(ts=T0 + timedelta(days=i), open=o, high=h, low=l, close=c, volume=v) for i, (o, h, l, c, v) in enumerate(rows)]


BASE_ROWS = [(100, 101, 99, 100.5, 1000), (100.5, 101.5, 99.5, 100, 1000)] * 6  # 12 ordinary candles


def test_candle_elements_commitment_and_aggression():
    cs = vol_bars(BASE_ROWS + [(100, 106, 99.9, 105.9, 3000), (105.9, 106, 100, 100.2, 300), (100.2, 101.5, 97, 100.3, 1000)])
    f = read_candles(cs, [], CandleParams(), _VP(lookback=10), OrderFlowParams())
    big_up, big_down, wick = f[12], f[13], f[14]
    assert "large_bullish_body" in big_up.elements and big_up.commitment == "genuine" and big_up.aggressive == "bullish"
    assert "large_bearish_body" in big_down.elements and big_down.commitment == "thin"
    assert "long_lower_wick" in wick.elements and wick.defense is None  # no key level here
    assert "sellers were absorbed" in big_up.read and "reverse" in big_down.read


def test_long_lower_wick_at_key_level_is_defense_and_checklist():
    cs = vol_bars(BASE_ROWS + [(100.2, 101.5, 97, 100.3, 1600)])
    swing = Swing(index=0, ts=cs[0].ts, kind="low", price=97.2, confirmed_index=2, strength=3, level="intermediate", move=1, move_pct=1)
    r = analyze_order_flow(cs, [swing], [], [], ["ranging"] * len(cs), vp=_VP(lookback=10))
    f = r.candles[-1]
    assert f.defense == "buyers" and "active defense by buyers" in f.read
    assert len(f.checklist) == 5 and f.checklist[3].startswith("Yes") and f.checklist[1].startswith("Yes")


def test_absorption_at_level_then_breakout_direction():
    rally = [(78 + 2 * k - 0.3 + 0.3, 80 + 2 * k + 0.3, 78 + 2 * k - 0.3, 80 + 2 * k, 1000) for k in range(11)]  # trending in, not tight
    tight = [(100, 100.4, 99.8, 100.2, 1000)] * 6
    cs = vol_bars(rally + tight + [(100.2, 104, 100.1, 103.8, 2000), (103.8, 104.5, 103, 104.2, 1000)])
    lv = key_levels([Swing(index=0, ts=cs[0].ts, kind="low", price=99.8, confirmed_index=2, strength=3, level="intermediate", move=1, move_pct=1)], [], [])
    a = find_absorptions(cs, lv, CandleParams(), OrderFlowParams())
    ab = [x for x in a if x.breakout_index == 17][0]
    assert ab.start_index >= 10 and ab.end_index == 16
    assert ab.status == "broke_up" and ab.aggressive_breakout and "buyers were absorbing" in ab.note
    assert find_absorptions(cs, [], CandleParams(), OrderFlowParams()) == []  # needs a key level


def _ob(direction, low, high, idx=1, known=2):
    return OrderBlock(id=0, direction=direction, index=idx, ts=T0, high=high, low=low, displacement_end=known, known_index=known,
                      displacement=2, checks=[], criteria_met=3, valid=True, location=[])


def test_reactions_defense_unchallenged_exit_and_conflict():
    above = [(106, 107, 105, 106.5, 1000), (106.5, 107.5, 105.5, 106, 1000)] * 3
    # shrinking candles down into a bullish OB at 100-102, then a rejection wick: defense, held
    defend = above + [(106, 106.2, 104, 104.2, 1000), (104.2, 104.3, 103, 103.2, 1000), (103.2, 103.3, 102.5, 102.8, 1000),
                      (102.8, 103.6, 100.5, 103.4, 1000)] + [(103.4, 104, 103, 103.8, 1000)] * 6
    r = analyze_order_flow(vol_bars(defend), [], [_ob("bullish", 100, 102)], [], ["bullish"] * len(defend), vp=_VP(lookback=4)).reactions[0]
    assert (r.side, r.approach, r.outcome, r.conflict) == ("support", "defense", "held", False)
    # large wickless candles on high volume straight through it: unchallenged, defender exited, conflict
    charge = above + [(106, 106.05, 102.6, 102.65, 4000), (102.65, 102.7, 98, 98.05, 4000)] + [(98, 98.5, 97, 97.5, 1000)] * 6
    r2 = analyze_order_flow(vol_bars(charge), [], [_ob("bullish", 100, 102)], [], ["bullish"] * len(charge), vp=_VP(lookback=4)).reactions[0]
    assert (r2.approach, r2.outcome, r2.defender_exited, r2.expected_hold, r2.conflict) == ("unchallenged", "broke", True, True, True)
    assert "Warning" in r2.note and "defender exited" in r2.note


def test_analysis_api_order_flow_and_4h():
    r = client.post("/api/analysis", json={"symbol": "TCS", "interval": "4h", "bars": 200}).json()
    assert r["interval"] == "4h" and r["htf_interval"] == "1d" and len(r["candles"]) == 200
    assert len(r["order_flow"]["candles"]) == 200 and all(len(c["checklist"]) == 5 for c in r["order_flow"]["candles"])
    specs = client.get("/api/analysis/params").json()
    assert {p["name"] for p in specs["order_flow"]} >= {"absorption_min_candles", "level_tolerance", "tiny_wick_pct"}


# ---------- supply and demand zones (video 18) ----------

from app.analysis.supplydemand import SupplyDemandParams, analyze_supply_demand, find_zones

FLAT_ROWS = [(100, 100.6, 99.4, 100.2), (100.2, 100.6, 99.4, 100)] * 6


def test_demand_zone_boundaries_quality_and_nested_ob():
    rows = FLAT_ROWS + [(100, 100.3, 99, 99.6), (99.6, 103, 99.5, 102.9), (102.9, 106, 102.8, 105.9)] + [(105.9, 106.5, 105.5, 106)] * 3
    cs = bars(rows)
    z = find_zones(cs, SupplyDemandParams())[0]
    assert (z.kind, z.base_end, z.departure_end) == ("demand", 12, 14)
    assert z.bottom == 99 and z.top == max(c.close for c in cs[z.base_start:13])  # lowest low / highest close of the origin
    assert z.checks[0].passed and z.checks[1].passed and z.quality in ("high", "medium")
    assert len(find_zones(cs, SupplyDemandParams())) == 1  # the continuation candle is not a second origin
    zs = analyze_supply_demand(cs, [], [], [_ob("bullish", 99, 100.3, idx=12, known=14)])
    assert zs[0].ob_id == 0 and zs[0].ob_top == min(100.3, zs[0].top) and zs[0].ob_bottom == 99 and zs[0].status == "fresh"


def test_extended_base_scores_lower_and_supply_mirror():
    base = [(100.1, 100.4, 99.9, 100), (100, 100.3, 99.8, 100.1)] * 3
    rows = FLAT_ROWS + base + [(100, 100.2, 97, 97.1), (97.1, 97.2, 94, 94.1)] + [(94.1, 94.5, 93.8, 94)] * 3
    z = find_zones(bars(rows), SupplyDemandParams())[0]
    assert z.kind == "supply" and z.base_candles == 6 and z.base_end == 17 and not z.checks[2].passed
    assert z.top == max(c.high for c in bars(rows)[z.base_start:18]) and z.bottom == min(c.close for c in bars(rows)[z.base_start:18])


def test_zone_visits_entry_stop_target_and_invalidation():
    rows = FLAT_ROWS + [(100, 100.3, 99, 99.6), (99.6, 103, 99.5, 102.9), (102.9, 106, 102.8, 105.9), (105.9, 107, 105.5, 106.5),
                        (106.5, 106.8, 102, 102.2), (102.2, 102.4, 100, 100.2), (100.2, 101.8, 99.2, 101.6), (101.6, 104, 101.5, 103.8),
                        (103.8, 107.5, 103.7, 107.4)]
    cs = bars(rows)
    sw = Swing(index=15, ts=cs[15].ts, kind="high", price=107, confirmed_index=16, strength=2, level="minor", move=1, move_pct=1)
    z = analyze_supply_demand(cs, [sw], [], [])[0]
    s = z.setups[0]
    assert z.visits == [17] and z.status == "tested"  # first return into the zone (top = highest origin close)
    assert (s.confirmation, s.entry_index, s.entry) == ("close back out", 18, 101.6)
    assert abs(s.stop - 99 * 0.9995) < 0.01  # beyond the whole zone, wicks included
    assert (s.target, s.target_source, s.outcome) == (106.5, "next supply zone", "target")
    broken = analyze_supply_demand(bars(rows[:18] + [(100.2, 100.3, 97, 97.5)]), [], [], [])[0]
    assert broken.status == "invalidated" and broken.setups == []


def test_third_visit_without_reaction_weakens():
    rows = FLAT_ROWS + [(100, 100.3, 99, 99.6), (99.6, 103, 99.5, 102.9), (102.9, 106, 102.8, 105.9)]
    for _ in range(3):  # three shallow visits that never move 1 average range away
        rows += [(101, 101.2, 100.4, 100.6), (100.6, 100.8, 99.4, 99.7), (99.7, 100.4, 99.5, 100.3)]
    z = analyze_supply_demand(bars(rows), [], [], [], SupplyDemandParams(reaction_ratio=5))[0]
    assert len(z.visits) >= 3 and z.status == "weakened"


def test_analysis_api_supply_demand():
    r = client.post("/api/analysis", json={"symbol": "INFY", "interval": "1d"}).json()
    assert all(z["bottom"] < z["top"] and z["quality"] in ("high", "medium", "low") for z in r["zones"])
    assert {p["name"] for p in client.get("/api/analysis/params").json()["supply_demand"]} >= {"displacement_ratio", "weakened_visits"}


# ---------- confluence (video 19) ----------

from app.analysis.confluence import ConfluenceParams, score_setup
from app.analysis.liquidity import LiquidityResult, Sweep

SD_ROWS = FLAT_ROWS + [(100, 100.3, 99, 99.6), (99.6, 103, 99.5, 102.9), (102.9, 106, 102.8, 105.9), (105.9, 107, 105.5, 106.5),
                       (106.5, 106.8, 102, 102.2), (102.2, 102.4, 100, 100.2), (100.2, 101.8, 99.2, 101.6), (101.6, 104, 101.5, 103.8),
                       (103.8, 107.5, 103.7, 107.4)]


def _cf_inputs(cs, minutes=1440):
    ext, internal = analyze_structure(cs, 2, 2), analyze_structure(cs, 1, 2)
    z = analyze_supply_demand(cs, [], [], [])[0]
    vol = analyze_volume(cs, [], [], [], ext.trend_by_bar, ext.trend)
    ses = analyze_sessions(cs, minutes, [])
    return ext, internal, z, vol, ses


def _sweep(cs, i, extreme):
    return Sweep(index=i, ts=cs[i].ts, side="sell_side", direction="bullish", pool_id=0, pool_kind="swing", level=99.5,
                 extreme=extreme, wick_pct=0.5, close_location=0.8, touches=1, status="held", note="")


def test_confluence_factors_grade_and_stop_beyond_sweep_wick():
    cs = bars(SD_ROWS)
    ext, internal, z, vol, ses = _cf_inputs(cs)
    s = z.setups[0]
    liq = LiquidityResult(pools=[], sweeps=[_sweep(cs, 17, 98.6)], round_step=10, round_levels=[])
    c = score_setup(z, s, cs, 1440, ext, internal, liq, [], vol, ses, [z], lambda ts: "bullish", None, 0.8, ConfluenceParams())
    f = {x.key: x.status for x in c.factors}
    assert f["structure"] == "met" and f["liquidity"] == "met" and f["time"] == "n/a" and f["reaction"] == "met"
    assert c.applicable == 4 and c.met == sum(v == "met" for v in f.values())
    assert abs(c.stop - 98.6 * 0.9995) < 0.01  # beyond the sweep wick, which is below the zone
    assert len(c.checklist) == 8 and next(q for q in c.checklist if q.name == "session").passed is None
    assert c.verdict == "meaningful confluence" and c.grade in ("A", "B")


def test_confluence_against_htf_and_stale_zone_say_cut_size_or_pass():
    cs = bars(SD_ROWS)
    ext, internal, z, vol, ses = _cf_inputs(cs)
    liq = LiquidityResult(pools=[], sweeps=[], round_step=10, round_levels=[])
    stale = z.setups[0].model_copy(update={"visit": 3})
    c = score_setup(z, stale, cs, 1440, ext, internal, liq, [], vol, ses, [z], lambda ts: "bearish", None, 0.8, ConfluenceParams())
    assert any("Against" in r for r in c.reducers) and any("stale" in r for r in c.reducers)
    assert c.verdict == "cut size or pass" and c.grade == "D"


def test_confluence_session_factor_only_on_intraday_entries():
    rows = [(r[0], r[1], r[2], r[3]) for r in SD_ROWS]
    cs = day_bars(D2, rows, step=3)  # 3-minute bars from 9:15 IST: entry (bar 18) at 10:09, inside the opening segment
    ext, internal, z, vol, ses = _cf_inputs(cs, 3)
    liq = LiquidityResult(pools=[], sweeps=[], round_step=10, round_levels=[])
    c = score_setup(z, z.setups[0], cs, 3, ext, internal, liq, [], vol, ses, [z], lambda ts: "bullish", None, 0.8, ConfluenceParams())
    assert next(x for x in c.factors if x.key == "time").status == "met" and c.applicable == 5


def test_confluence_counts_each_framework_once():
    cs = bars(SD_ROWS)
    ext, internal, z, vol, ses = _cf_inputs(cs)
    z2 = z.model_copy(update={"ob_id": 0, "ob_top": 99.6, "ob_bottom": 99})  # nested OB is part of the level framework
    liq = LiquidityResult(pools=[], sweeps=[], round_step=10, round_levels=[])
    a = score_setup(z, z.setups[0], cs, 1440, ext, internal, liq, [], vol, ses, [z], lambda ts: "bullish", None, 0.8, ConfluenceParams())
    b = score_setup(z2, z.setups[0], cs, 1440, ext, internal, liq, [], vol, ses, [z2], lambda ts: "bullish", None, 0.8, ConfluenceParams())
    assert a.met == b.met and a.met <= a.applicable <= 5
    assert next(q for q in b.checklist if q.name == "nested_ob").passed and not next(q for q in a.checklist if q.name == "nested_ob").passed


def test_analysis_api_confluence_and_workflow():
    r = client.post("/api/analysis", json={"symbol": "TCS", "interval": "4h"}).json()["confluence"]
    assert [w["step"] for w in r["workflow"]] == [1, 2, 3, 4, 5, 6] and r["workflow"][4]["status"] == "n/a"
    assert all(s["grade"] in "ABCD" and s["met"] <= s["applicable"] and len(s["checklist"]) == 8 for s in r["setups"])
    assert all(next(f for f in s["factors"] if f["key"] == "time")["status"] == "n/a" for s in r["setups"])
    assert {p["name"] for p in client.get("/api/analysis/params").json()["confluence"]} >= {"min_factors", "min_rr", "stale_visit"}
