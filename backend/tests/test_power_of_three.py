"""Video 29: Power of 3 / AMD on the weekly candle."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from fastapi.testclient import TestClient

from app.analysis.power_of_three import AmdParams, amd_example, analyze_amd, read_candle
from app.broker.demo import DemoBroker
from app.core.models import Candle, OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan

T0 = datetime(2026, 3, 2, 3, 45, tzinfo=timezone.utc)  # Monday 9:15 IST


def _c(i, o, h, lo, c):
    return Candle(ts=T0 + timedelta(days=(i // 5) * 7 + i % 5), open=o, high=h, low=lo, close=c, volume=1000)


WEEK1 = [(1600, 1625, 1580, 1590), (1590, 1600, 1560, 1570), (1570, 1580, 1540, 1550), (1550, 1560, 1520, 1530), (1530, 1540, 1495, 1500)]
ACCUM = [(1500, 1515, 1485, 1505), (1505, 1512, 1480, 1495)]


def _run(rest):
    rows = WEEK1 + ACCUM + rest
    cs = [_c(i, *r) for i, r in enumerate(rows)]
    ext = NS(trend_by_bar=["bullish"] * len(cs))
    internal = NS(events=[NS(kind="CHoCH", direction="bullish", index=8)])
    fvgs = [NS(direction="bullish", index=8, known_index=8, bottom=1487.5, top=1497.5)]
    return analyze_amd(cs, "1d", ext, internal, fvgs, [], None, None, 50, AmdParams(bias_votes=1))


def test_weekly_amd_long_below_the_open():
    r = _run([(1495, 1498, 1460, 1485), (1486, 1560, 1484, 1555), (1555, 1630, 1490, 1612.5), (1612, 1630, 1600, 1620)])
    assert r.parent == "1w"
    w = r.periods[1]
    assert (w.accum_low, w.accum_high, w.open) == (1480, 1515, 1500)
    assert w.bias == "bullish" and w.manipulation_index == 7 and w.manipulation_extreme == 1460 and w.beyond_open
    assert w.back_inside_index == 7 and w.state == "entry" and w.entry_index == 9 and w.entry == 1497.5
    assert w.stop == round(1460 * 0.999, 2) and w.target == 1625 and "previous week's high" in w.target_source
    assert w.below_open and w.meets_rr and w.outcome == "target"
    assert w.candle.clean and w.candle.path.startswith("open → low")


def test_accepted_below_the_range_invalidates():
    r = _run([(1495, 1498, 1460, 1470), (1470, 1475, 1450, 1455), (1455, 1460, 1440, 1445), (1445, 1450, 1430, 1440)])
    assert r.periods[1].state == "invalidated"


def test_breakout_without_manipulation_is_not_chased():
    r = _run([(1495, 1530, 1490, 1525)])
    assert r.periods[1].state == "no_manipulation"


def test_candle_read_bearish_and_no_parent_for_weekly():
    rd = read_candle(100, 104, 90, 91, AmdParams())
    assert rd.direction == "bearish" and rd.clean and rd.path == "open → high → low → close"
    assert analyze_amd([], "1w", None, None, [], [], None, None).parent is None


def test_example_original_and_nse():
    e = amd_example()
    assert e["original"]["rr"] == 3.31 and e["nse"]["rr"] == 3.31
    assert e["nse"]["shares"] == 250 and e["nse"]["position"] <= 500_000 and e["nse"]["win_rupees"] == 33125


def test_gate_amd_rule():
    d = SimulatedDataProvider()
    g = RiskGate(DemoBroker(d, 1_000_000), d)
    ltp = d.quote("SBIN").ltp
    base = dict(symbol="SBIN", entry=ltp, stop=round(ltp * 0.97, 2), targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)
    above = g.create_plan(TradePlan(period_open=round(ltp * 0.99, 2), **base))
    o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=above.id))
    assert o.status.value == "REJECTED" and "period open" in o.message
    g.cancel_plan(above.id)
    tight = g.create_plan(TradePlan(period_open=round(ltp * 1.01, 2), manipulation_low=round(ltp * 0.98, 2), **base))
    assert g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=tight.id)).status.value == "FILLED"


def test_api():
    c = TestClient(app)
    for iv in ("1d", "4h", "1h"):
        j = c.post("/api/analysis", json={"symbol": "SBIN", "interval": iv}).json()
        a = j["amd"]
        assert a["parent"] == ("1d" if iv == "1h" else "1w") and len(a["plan"]) == 6 and len(a["mistakes"]) == 4
        for p in a["periods"]:
            if p["state"] == "entry":
                assert p["entry_index"] > p["manipulation_index"]  # never the manipulation move itself
                assert (p["stop"] < p["manipulation_extreme"]) if p["bias"] == "bullish" else (p["stop"] > p["manipulation_extreme"])
    assert any(s["name"] == "bias_votes" for s in c.get("/api/analysis/params").json()["amd"])
    assert c.get("/api/risk/location").json()["amd"]["nse"]["rr"] == 3.31
