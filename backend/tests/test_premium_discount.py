"""Video 24: premium vs discount."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.analysis.premium_discount import (PdParams, analyze_premium_discount, filter_verdict, half_of,
                                           location_at, location_comparison, location_example, zone_location)
from app.analysis.structure import analyze_structure
from app.broker.demo import DemoBroker
from app.core.models import Candle, OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _cs(closes):
    out, prev = [], closes[0]
    for k, c in enumerate(closes):
        o = prev
        out.append(Candle(ts=T0 + timedelta(days=k), open=o, high=max(o, c) + 0.5, low=min(o, c) - 0.5, close=c, volume=1000))
        prev = c
    return out


# HH/HL uptrend: 110 / 104 / 115 / 108, then a close above 115 (BOS) runs to 125 and pulls back to 118
UP = [100, 103, 106, 110, 108, 106, 104, 107, 111, 115, 113, 110, 108, 111, 114, 117, 121, 125, 123, 121, 119, 117, 118]


def test_half_and_zone_location():
    assert half_of(6340, 6200, 6600) == (35.0, "discount")
    assert half_of(6550, 6200, 6600)[1] == "premium"
    assert half_of(6400, 6200, 6600)[1] == "equilibrium"


def test_range_from_latest_impulse_and_filter():
    cs = _cs(UP)
    ext = analyze_structure(cs, 2, 2)
    pd = analyze_premium_discount(cs, 1440, ext, None, None, [], [], [])
    assert pd.ranges, "a bullish BOS draws a range"
    r = pd.ranges[-1]
    assert r.direction == "bullish" and r.source == "BOS"
    assert (r.low, r.start_index) == (107.5, 12)  # the higher low the leg launched from
    assert r.high == 125.5 and r.end_fixed_index is not None  # the leg's high, fixed by the swing high
    assert r.equilibrium == 116.5
    assert pd.state.half == "premium"  # last close 118
    assert pd.state.verdict == "wait"
    # No look-ahead: at the break candle the leg ends at that candle's high.
    early = location_at(cs, pd.ranges, r.break_index)
    assert early.high == cs[r.break_index].high


def test_filter_verdict_trend_first():
    from app.analysis.premium_discount import PdRange
    r = PdRange(id="x", direction="bullish", source="BOS", break_index=1, known_index=1, start_index=0, start=100,
                end_index=2, end=120, low=100, high=120, equilibrium=110)
    assert filter_verdict("bullish", None, r, "discount")[0] == "look for buys"
    assert filter_verdict("bullish", None, r, "premium")[0] == "wait"
    assert filter_verdict("bearish", None, r, "discount")[0] == "wait"  # range against the trend
    assert filter_verdict("bullish", "bearish", r, "discount")[0] == "wait"  # HTF against: falling knife
    assert filter_verdict("ranging", None, r, "discount")[0] == "wait"
    assert zone_location("bullish", 105, 102, r) == ("discount", "high")
    assert zone_location("bullish", 115, 112, r) == ("premium", "low")
    assert zone_location("bullish", 112, 108, r) == ("straddles", "medium")
    assert zone_location("bearish", 118, 114, r) == ("premium", "medium")  # right half, but the range points up


def test_broken_range_is_stale_and_ltf_warning():
    cs = _cs(UP + [112, 108, 105, 103])  # closes below the leg's start
    ext = analyze_structure(cs, 2, 2)
    pd = analyze_premium_discount(cs, 60, ext, None, None, [], [], [])
    assert pd.ranges[-1].broken_index == len(UP) + 2 and pd.ranges[-1].status == "broken"  # close 105 < 107.5
    assert pd.current is None and pd.state.verdict == "wait"
    assert any("Stale range" in w for w in pd.state.warnings)
    assert any("Mixed timeframes" in w for w in pd.state.warnings)


def test_video_examples_in_inr():
    c = location_comparison()
    a, b = c["rows"]
    assert a.half == "premium" and a.r_multiple == 0.83  # video ~0.8R
    assert b.half == "discount" and b.r_multiple == 4.33  # video ~4.3R
    e = location_example()
    assert e["r_multiple"] == 4.0 and e["shares"] == 166 and e["position_pct"] == 35.0
    assert e["capped_shares"] == 166  # ₹2.2 lakh position: fits the 50% cap, no shrinking
    assert c["original"]["market"].startswith("Bitcoin") and len(c["steps"]) == 4


def _gate():
    d = SimulatedDataProvider()
    return RiskGate(DemoBroker(d, 1_000_000), d), d


def test_gate_refuses_buy_in_premium():
    g, d = _gate()
    ltp = d.quote("SBIN").ltp
    base = dict(symbol="SBIN", entry=ltp, stop=round(ltp * 0.97, 2), targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)  # a clean plan, so the video 23 tilt checks pass
    prem = g.create_plan(TradePlan(**base, range_low=round(ltp * 0.8, 2), range_high=round(ltp * 1.05, 2)))
    o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=prem.id))
    assert o.status.value == "REJECTED" and "premium" in o.message
    disc = g.create_plan(TradePlan(**base, range_low=round(ltp * 0.9, 2), range_high=round(ltp * 1.3, 2)))
    assert g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=disc.id)).status.value == "FILLED"


def test_gate_rule_off_and_no_range():
    g, d = _gate()
    g.params = g.params.model_copy(update={"location_rule": 0})
    ltp = d.quote("INFY").ltp
    p = g.create_plan(TradePlan(symbol="INFY", entry=ltp, stop=round(ltp * 0.97, 2),
                                targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                                setup_grade="B", checklist_done=True, range_low=round(ltp * 0.8, 2), range_high=round(ltp * 1.05, 2)))
    assert g.place_order(OrderRequest(symbol="INFY", side=Side.BUY, quantity=1, plan_id=p.id)).status.value == "FILLED"


def test_plan_range_validation():
    import pytest
    with pytest.raises(ValueError):
        TradePlan(symbol="X", entry=100, stop=95, targets=[TargetLeg(price=110, close_pct=100)], range_low=100)
    with pytest.raises(ValueError):
        TradePlan(symbol="X", entry=100, stop=95, targets=[TargetLeg(price=110, close_pct=100)], range_low=120, range_high=90)


def test_api_analysis_and_examples():
    c = TestClient(app)
    j = c.post("/api/analysis", json={"symbol": "SBIN", "interval": "1d"}).json()
    pd = j["premium_discount"]
    assert len(pd["state"]["checklist"]) == 5 and pd["ranges"]
    assert all(o["pd_weight"] in ("high", "medium", "low") for o in j["order_blocks"])
    for s in j["confluence"]["setups"]:
        assert len(s["pd_checklist"]) == 5
        wrong = "premium" if s["direction"] == "bullish" else "discount"
        if s["location"] == wrong:
            assert s["verdict"] == "cut size or pass"
            assert any("of the range" in r for r in s["reducers"])
    ex = c.get("/api/risk/location").json()
    assert ex["example"]["r_multiple"] == 4.0
    assert c.post("/api/analysis", json={"symbol": "SBIN", "interval": "4h", "premium_discount": {"equilibrium_pct": 60}}).status_code == 200
    assert PdParams().equilibrium_pct == 50
