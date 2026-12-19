"""Video 26: breaker and mitigation blocks."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.analysis.breakers import BreakerParams, analyze_breakers, breaker_example
from app.analysis.liquidity import LiquidityResult, Pool
from app.analysis.structure import analyze_structure
from app.broker.demo import DemoBroker
from app.core.models import Candle, OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
NOLIQ = LiquidityResult(pools=[], sweeps=[], round_step=1, round_levels=[])


def _cs(rows):
    return [Candle(ts=T0 + timedelta(days=k), open=o, high=h, low=lo, close=c, volume=1000) for k, (o, h, lo, c) in enumerate(rows)]


def _walk(closes, start):
    out, p = [], start
    for c in closes:
        out.append((p, max(p, c) + 0.3, min(p, c) - 0.3, c))
        p = c
    return out


# Downtrend; lower high at 119.3 made by an up candle (the old bearish OB); a lower low at 110.7 sweeps 113.7;
# a displacement candle breaks above 119.3 (CHoCH); the pullback returns to the zone and closes back above its middle.
DOWN = [130, 128, 125, 122, 120, 122, 124, 126, 124, 121, 118, 116, 114, 115.5, 117, 119, 118, 116, 114, 112, 111, 112.5]
UP = [(112.5, 118, 112.4, 117.8), (117.8, 123.5, 117.7, 123.3), (123.3, 126, 123, 125.6), (125.6, 128, 125.4, 127.6),
      (127.6, 128.2, 126, 126.4), (126.4, 126.6, 123, 123.4), (123.4, 123.6, 119.6, 120.2), (120.2, 122.8, 118.8, 122.4),
      (122.4, 126, 122.2, 125.8), (125.8, 129.5, 125.6, 129.2)]


def _bull(cs):
    ext = analyze_structure(cs, 2, 2)
    return [b for b in analyze_breakers(cs, ext, NOLIQ, [], [], None, 1440).breakers if b.direction == "bullish"][0]


def test_breaker_detected_with_zone_sweep_and_displacement():
    b = _bull(_cs(_walk(DOWN, 131) + UP))
    assert b.kind == "breaker" and b.break_kind == "CHoCH"
    assert (b.top, b.bottom) == (119.3, 116.7)  # the full high-to-low of the last up candle at the broken swing
    assert b.sweep_price < b.prior_price  # lower low took the sell-side liquidity
    assert b.displacement
    assert b.touches == [29] and b.status == "tested"
    s = b.setups[0]
    assert s.touch == 1 and s.entry == 122.4
    assert s.stop < b.bottom  # beyond the full zone with a buffer, never inside it
    assert s.stop == round(116.7 * (1 - 0.003), 2)
    assert s.verdict == "pass" and "R:R" in s.note  # no target level here
    assert [q.name for q in s.checklist] == ["displacement_break", "old_ob", "prior_sweep", "discount", "inducement_swept",
                                             "first_return", "reaction", "stop_and_rr"]


def test_mitigation_when_no_sweep():
    down = list(DOWN)
    down[18:22] = [116, 115, 114.5, 115]  # higher low (114.2) instead of sweeping 113.7
    b = _bull(_cs(_walk(down, 131) + [(115, 118, 114.9, 117.8)] + UP[1:]))
    assert b.kind == "mitigation"


def test_target_from_liquidity_and_take():
    cs = _cs(_walk(DOWN, 131) + UP)
    pool = Pool(id=1, side="buy_side", kind="swing", level=145.0, swing_indexes=[0], touches=1, significance="major",
                start_index=0, start_ts=T0, status="active")
    ext = analyze_structure(cs, 2, 2)
    b = [x for x in analyze_breakers(cs, ext, LiquidityResult(pools=[pool], sweeps=[], round_step=1, round_levels=[]), [], [],
                                     None, 1440).breakers if x.direction == "bullish"][0]
    s = b.setups[0]
    assert s.target == round(145 * (1 - 0.0015), 2) and s.meets_rr
    assert s.verdict == "take" and s.size_factor == 1.0
    # The higher timeframe against it turns it into a pass (mistake 5).
    b2 = [x for x in analyze_breakers(cs, ext, LiquidityResult(pools=[pool], sweeps=[], round_step=1, round_levels=[]), [], [],
                                      lambda ts: "bearish", 1440).breakers if x.direction == "bullish"][0]
    assert b2.setups[0].verdict == "pass"


def test_weak_break_without_displacement():
    cs = _cs(_walk(DOWN, 131) + UP)
    ext = analyze_structure(cs, 2, 2)
    p = BreakerParams(displacement_ranges=5)
    b = [x for x in analyze_breakers(cs, ext, NOLIQ, [], [], None, 1440, p).breakers if x.direction == "bullish"][0]
    assert not b.displacement and "weak" in b.displacement_detail


def test_depleted_after_three_touches():
    extra = [(129.2, 129.4, 119.0, 121), (121, 125, 120.8, 124.8), (124.8, 125, 119.1, 120.5), (120.5, 124, 120.4, 123.9)]
    b = _bull(_cs(_walk(DOWN, 131) + UP + extra))
    assert len(b.touches) >= 3 and b.status == "depleted"


def test_example_in_inr():
    e = breaker_example()
    brk, mit = e["rows"]
    assert brk["r_multiple"] == 4.0 and brk["shares"] == 166
    assert mit["risk_pct"] == 0.5 and mit["result_r"] == 2.0
    assert e["equilibrium"] == 1470.0 and e["zone"][1] <= e["equilibrium"]  # breaker in discount
    assert brk["capped_shares"] == brk["shares"] and e["original"]["market"].startswith("Bitcoin")  # fits the 50% cap


def test_gate_caps_mitigation_plan():
    d = SimulatedDataProvider()
    g = RiskGate(DemoBroker(d, 1_000_000), d)
    ltp = d.quote("SBIN").ltp
    stop = round(ltp * 0.97, 2)
    full = int(10_000 // (ltp - stop))
    base = dict(symbol="SBIN", entry=ltp, stop=stop, targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)
    m = g.create_plan(TradePlan(zone_kind="mitigation", **base))
    o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=full, plan_id=m.id))
    assert o.status.value == "REJECTED" and "mitigation" in o.message
    assert g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=full // 2, plan_id=m.id)).status.value == "FILLED"


def test_api():
    c = TestClient(app)
    j = c.post("/api/analysis", json={"symbol": "SBIN", "interval": "1d"}).json()
    br = j["breakers"]
    for b in br["breakers"]:
        assert b["kind"] in ("breaker", "mitigation")
        for s in b["setups"]:
            assert len(s["checklist"]) == 8
            assert (s["stop"] < b["bottom"]) if b["direction"] == "bullish" else (s["stop"] > b["top"])
            if b["kind"] == "mitigation" and s["verdict"] != "pass":
                assert s["verdict"] == "take, half size" and s["size_factor"] == 0.5
    for s in j["confluence"]["setups"]:
        if s["zone_kind"] == "MB":
            assert any("Mitigation block" in r for r in s["reducers"])
    assert c.get("/api/risk/location").json()["breaker"]["rows"][0]["r_multiple"] == 4.0
    assert c.post("/api/analysis", json={"symbol": "SBIN", "interval": "4h", "breakers": {"depleted_touches": 4}}).status_code == 200
