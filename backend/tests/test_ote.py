"""Video 30: Optimal Trade Entry (62-79% of a qualifying leg)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from fastapi.testclient import TestClient

from app.analysis.ote import OteParams, analyze_ote, ote_example
from app.broker.demo import DemoBroker
from app.core.models import Candle, OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan

T0 = datetime(2026, 3, 2, 3, 45, tzinfo=timezone.utc)
BASE = [(1500, 1505, 1495, 1500)] * 20
LEG = [(1500, 1502, 1460, 1495), (1495, 1535, 1490, 1532), (1532, 1550, 1528, 1545), (1545, 1548, 1530, 1535),
       (1535, 1540, 1515, 1520)]
WIN = [(1520, 1525, 1490, 1495), (1495, 1500, 1484, 1498), (1498, 1552, 1497, 1550), (1550, 1630, 1548, 1620)]


def _run(rest, trend="bullish", internal=None, **kw):
    rows = BASE + LEG + rest
    cs = [Candle(ts=T0 + timedelta(days=i), open=o, high=h, low=lo, close=c, volume=1000) for i, (o, h, lo, c) in enumerate(rows)]
    ext = NS(trend_by_bar=[trend] * len(cs), events=[])
    inter = NS(events=internal or [NS(kind="BOS", direction="bullish", index=21)])
    liq = NS(sweeps=[NS(index=20, direction="bullish", extreme=1460)],
             pools=[NS(side="buy_side", level=1625, status="active", start_index=5, end_index=None)])
    fvgs = [NS(direction="bullish", index=21, bottom=1482.5, top=1492.5)]
    obs = [NS(direction="bullish", valid=True, index=20, low=1460, high=1502)]
    per = [NS(start_index=15, end_index=len(cs) - 1, open=1500)]
    return analyze_ote(cs, ext, inter, liq, fvgs, obs, None, per, OteParams(**kw))


def test_qualifying_leg_limit_entry_partial_and_final():
    r = _run(WIN)
    s = r.setups[0]
    assert (s.origin, s.extreme, s.break_kind, s.end_index) == (1460, 1550, "BOS", 22)
    assert s.levels == {"50": 1505.0, "62": 1494.2, "70.5": 1486.55, "79": 1478.9} and s.zone == [1478.9, 1494.2]
    assert s.bias == "aligned" and s.factor_count == 3 and s.quality == "high"
    assert s.state == "entry" and s.entry_index == 26 and s.entry == 1486.55 and s.zone_index == 25
    assert s.stop == round(1460 * 0.999, 2) and s.t1 == 1550 and s.final == 1625
    assert s.r_t1 == round(63.45 / (1486.55 - s.stop), 2) and s.meets_rr
    assert s.outcome == "final" and s.result_r == round(0.5 * s.r_t1 + 0.5 * s.r_final, 2)


def test_breakeven_after_t1():
    s = _run(WIN[:3] + [(1550, 1552, 1480, 1485)]).setups[0]
    assert s.outcome == "t1_then_be" and s.result_r == round(0.5 * s.r_t1, 2)


def test_against_bias_and_no_displacement():
    assert _run(WIN, trend="bearish").setups[0].state == "against_bias"
    assert _run(WIN, displacement_ranges=20).setups == []


def test_shallow_reversal_is_ignored():
    s = _run([(1520, 1530, 1512, 1528), (1528, 1560, 1525, 1558)]).setups[0]
    assert s.state == "shallow" and s.entry is None and s.deepest_pct < 50


def test_confirm_entry_and_invalidation():
    ev = [NS(kind="BOS", direction="bullish", index=21), NS(kind="CHoCH", direction="bullish", index=26)]
    s = _run(WIN, internal=ev, entry_confirm=1).setups[0]
    assert s.entry_mode == "confirm" and s.state == "entry" and s.entry == 1498
    s = _run([(1520, 1522, 1455, 1458)], entry_confirm=1).setups[0]
    assert s.state == "invalidated"


def test_example_original_and_nse_same_r():
    ex = ote_example(1_000_000, 1, 50)
    o, n = ex["original"], ex["nse"]
    assert o["levels"]["70.5"] == 4114.62 and (o["entry"], o["stop"], o["t1"], o["final"]) == (4115, 4101, 4140, 4170)
    assert (n["r_t1"], n["r_final"]) == (o["r_t1"], o["r_final"]) == (1.79, 3.93)
    assert n["levels"]["70.5"] == 1486.55 and n["shares"] == 285 and n["position"] <= 500_000
    assert ex["stop_at_79"]["stop"] == 1478.9


def test_gate_ote_rule():
    d = SimulatedDataProvider()
    g = RiskGate(DemoBroker(d, 1_000_000), d)
    ltp = d.quote("SBIN").ltp
    base = dict(symbol="SBIN", entry=ltp, stop=round(ltp * 0.97, 2), targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)

    def buy(**leg):
        plan = g.create_plan(TradePlan(**leg, **base))
        o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=plan.id))
        if o.status.value != "FILLED":
            g.cancel_plan(plan.id)
        return o
    o = buy(ote_origin=round(ltp * 0.9, 2), ote_extreme=round(ltp * 1.05, 2), entry_method="limit")
    assert o.status.value == "REJECTED" and "OTE zone starts" in o.message
    o = buy(ote_origin=round(ltp * 0.96, 2), ote_extreme=round(ltp * 1.2, 2))
    assert o.status.value == "REJECTED" and "beyond the origin" in o.message
    assert buy(ote_origin=round(ltp * 0.98, 2), ote_extreme=round(ltp * 1.2, 2)).status.value == "FILLED"


def test_api():
    c = TestClient(app)
    r = c.post("/api/analysis", json={"symbol": "RELIANCE", "interval": "4h", "bars": 300})
    assert r.status_code == 200 and "checklist" in r.json()["ote"]
    assert any(s["name"] == "entry_confirm" for s in c.get("/api/analysis/params").json()["ote"])
    assert c.get("/api/risk/location").json()["ote"]["nse"]["r_final"] == 3.93
