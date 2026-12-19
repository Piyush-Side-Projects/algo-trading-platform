"""Video 31: the 7-stage entry model."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from fastapi.testclient import TestClient

from app.analysis.ote import OteParams, analyze_ote
from app.analysis.seven_stage import StageParams, analyze_stages, rollout_backtest, rules_version, seven_stage_example
from app.broker.demo import DemoBroker
from app.core.models import Candle, OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan
from app.risk.rules import RiskParams

T0 = datetime(2026, 3, 2, 3, 45, tzinfo=timezone.utc)
BASE = [(1500, 1505, 1495, 1500)] * 20
LEG = [(1500, 1502, 1460, 1495), (1495, 1535, 1490, 1532), (1532, 1550, 1528, 1545), (1545, 1548, 1530, 1535),
       (1535, 1540, 1515, 1520)]
WIN = [(1520, 1525, 1490, 1495), (1495, 1500, 1484, 1498), (1498, 1552, 1497, 1550), (1550, 1630, 1548, 1620)]


def _run(rest=WIN, trend="bullish", pd_rng=(1450, 1650), status="held", sweep_dir="bullish", **kw):
    rows = BASE + LEG + rest
    cs = [Candle(ts=T0 + timedelta(days=i), open=o, high=h, low=lo, close=c, volume=1000) for i, (o, h, lo, c) in enumerate(rows)]
    ext = NS(trend_by_bar=[trend] * len(cs), events=[])
    inter = NS(events=[NS(kind="BOS", direction="bullish", index=21)])
    liq = NS(sweeps=[NS(index=20, direction=sweep_dir, extreme=1460, level=1480, status=status)],
             pools=[NS(side="buy_side", level=1625, status="active", start_index=5, end_index=None)])
    fvgs = [NS(direction="bullish", index=21, known_index=22, bottom=1482.5, top=1492.5)]
    obs = [NS(direction="bullish", valid=True, index=20, low=1460, high=1502)]
    per = [NS(start_index=15, end_index=len(cs) - 1, open=1500, accum_end=16, accum_high=1505, accum_low=1495)]
    pd = [NS(low=pd_rng[0], high=pd_rng[1])]
    ote = analyze_ote(cs, ext, inter, liq, fvgs, obs, None, per, OteParams())
    import app.analysis.seven_stage as m
    real, m.location_at = m.location_at, (lambda c, r, j, eq: r[0] if r else None)  # one fixed range for the test
    try:
        return analyze_stages(cs, 1440, ext, liq, fvgs, obs, None, pd, 50, per, ote.setups, StageParams(**kw))
    finally:
        m.location_at = real


def test_all_seven_stages_pass_and_trade_result():
    r = _run()
    s = r.setups[0]
    assert [x.status for x in s.stages] == ["pass"] * 7 and s.first_failed is None and s.passed == 7
    assert s.entry == 1486.55 and s.outcome == "final" and s.result_r > 0
    assert r.stage_counts["all_passed"] == 1 and r.rollout.setups == 1 and r.rules_version == rules_version(StageParams(), OteParams())


def test_first_failure_stops_the_rest():
    s = _run(pd_rng=(1300, 1550)).setups[0]  # price in premium: bias reads disagree
    assert s.first_failed == "bias" and [x.status for x in s.stages][1:] == ["skipped"] * 6 and "Unclear" in s.blocker
    s = _run(status="broke_through").setups[0]
    assert s.first_failed == "trap" and s.passed == 3
    s = _run(rest=[(1520, 1530, 1512, 1528), (1528, 1560, 1525, 1558)]).setups[0]  # shallow, never reaches the OTE
    assert s.first_failed == "entry" and "don't chase" in s.blocker
    s = _run(min_rr=10).setups[0]
    assert s.first_failed == "risk"


def test_rollout_stats_and_version_changes_with_rules():
    st = rollout_backtest([2, -1, -1, 3, 0], 50)
    assert (st.setups, st.wins, st.losses, st.scratches, st.total_r, st.max_drawdown_r, st.ready) == (5, 2, 2, 1, 3, 2, False)
    assert rules_version(StageParams(), OteParams()) != rules_version(StageParams(min_rr=3), OteParams())


def test_example_mirrored_long_same_r():
    ex = seven_stage_example(1_000_000, 1, 50)
    assert (ex["original"]["r_t1"], ex["original"]["r_final"]) == (ex["nse"]["r_t1"], ex["nse"]["r_final"]) == (1.7, 4.7)
    n = ex["nse"]
    assert (n["entry"], n["stop"], n["t1"], n["final"], n["shares"]) == (1472, 1432, 1540, 1660, 250) and n["position"] <= 500_000
    assert len(ex["original"]["stages"]) == len(n["stages"]) == 7 and len(ex["skip"]) == 6


def test_gate_seven_stage_rules_freeze_and_rollout():
    d = SimulatedDataProvider()
    g = RiskGate(DemoBroker(d, 1_000_000), d, RiskParams())
    ltp = d.quote("SBIN").ltp
    stop = round(ltp * 0.97, 2)
    base = dict(symbol="SBIN", entry=ltp, stop=stop, targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True, entry_model="seven_stage")

    def buy(qty, **kw):
        plan = g.create_plan(TradePlan(**kw, **base))
        o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=qty, plan_id=plan.id))
        if o.status.value != "FILLED":
            g.cancel_plan(plan.id)
        return o
    assert "stage record" in buy(1).message
    assert "only 5 of 7" in buy(1, stages_passed=5, first_failed_stage="entry").message
    assert "rules version" in buy(1, stages_passed=7).message
    full = int(10_000 // (ltp - stop))
    o = buy(full, stages_passed=7, rules_version="aaaa1111")
    assert o.status.value == "REJECTED" and "live rollout" in o.message  # 0.5% until live matches the backtest
    assert buy(full // 2 - 1, stages_passed=7, rules_version="aaaa1111").status.value == "FILLED"
    assert g.frozen_version == "aaaa1111"
    g.inner.reset() if hasattr(g.inner, "reset") else None
    g._open.clear()
    o = buy(1, stages_passed=7, rules_version="bbbb2222")
    assert o.status.value == "REJECTED" and "rules changed" in o.message
    st = g.model_status()
    assert st["risk_pct_now"] == 0.5 and st["frozen_version"] == "aaaa1111"


def test_api():
    c = TestClient(app)
    j = c.post("/api/analysis", json={"symbol": "SBIN", "interval": "1d"}).json()["seven_stage"]
    assert len(j["mistakes"]) == 4 and len(j["rollout_plan"]) == 3 and "all_passed" in j["stage_counts"]
    for s in j["setups"]:
        assert len(s["stages"]) == 7 and (s["first_failed"] is None) == (s["passed"] == 7)
    b = c.post("/api/analysis/seven-stage/backtest", json={"interval": "1d", "symbols": ["SBIN", "TCS"], "bars": 300}).json()
    assert b["stats"]["target"] == 50 and len(b["rules_version"]) == 8
    assert c.get("/api/broker/model-status").json()["risk_pct_now"] == 0.5
    assert c.get("/api/risk/location").json()["seven_stage"]["nse"]["r_final"] == 4.7
