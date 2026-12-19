"""Video 25: inducement."""
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.analysis.inducement import InducementParams, analyze_inducement, inducement_example
from app.analysis.liquidity import LiquidityResult
from app.analysis.premium_discount import analyze_premium_discount
from app.analysis.structure import analyze_structure
from app.broker.demo import DemoBroker
from app.core.models import Candle, OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _c(k, o, h, lo, c):
    return Candle(ts=T0 + timedelta(days=k), open=o, high=h, low=lo, close=c, volume=1000)


def _series(tail):
    """HH/HL uptrend, BOS above 115 runs to 125.5; then `tail` candles as (o, h, l, c)."""
    closes = [100, 103, 106, 110, 108, 106, 104, 107, 111, 115, 113, 110, 108, 111, 114, 117, 121, 125, 123, 121]
    out, prev = [], closes[0]
    for k, c in enumerate(closes):
        out.append(_c(k, prev, max(prev, c) + 0.5, min(prev, c) - 0.5, c))
        prev = c
    for o, h, lo, c in tail:
        out.append(_c(len(out), o, h, lo, c))
    return out


class _Ob:
    """A minimal valid bullish order block in discount (range 107.5–125.5, 50% = 116.5)."""
    def __init__(self, low=110.0, high=112.0, known=13, touch=None):
        self.id, self.valid, self.direction, self.known_index = 1, True, "bullish", known
        self.low, self.high, self.touch_index, self.status = low, high, touch, "untouched"


# pullback: higher low at 120 in premium (first pullback, minor), bounce, sweep it, drop into the OB, react
TAIL = [(121, 121.5, 120.0, 120.5), (120.5, 122.5, 120.3, 122), (122, 122.4, 121, 121.2),
        (121.2, 121.4, 117, 117.5), (117.5, 117.8, 113, 113.5), (113.5, 113.6, 111, 111.6),
        (111.6, 114.5, 111.2, 114.2), (114.2, 119, 114, 118.8), (118.8, 126, 118.5, 125.8)]


def _run(cs, obs, p=None):
    ext = analyze_structure(cs, 2, 2)
    internal = analyze_structure(cs, 1, 2)
    pd = analyze_premium_discount(cs, 1440, ext, None, None, [], obs, [])
    liq = LiquidityResult(pools=[], sweeps=[], round_step=1, round_levels=[])
    return analyze_inducement(cs, 1440, internal, pd.ranges, pd.ranges[0], obs, [], liq, p), pd


def test_inducement_labelled_and_golden_rule_entry():
    cs = _series(TAIL)
    res, pd = _run(cs, [_Ob()])
    lab = [i for i in res.inducements if i.labelled]
    assert lab, "the first higher low in premium with an OB below it is inducement"
    first = lab[0]
    keys = {s.key for s in first.signs if s.met}
    assert {"first_pullback", "in_premium", "better_zone_beyond"} <= keys and first.score >= 2
    st = res.setups[0]
    assert st.swept_index is not None and st.poi_index is not None and st.poi_index >= st.swept_index
    assert st.state == "entry" and st.entry_index > st.poi_index  # sweep alone was not the trigger
    assert st.stop < 110.0  # beyond the whole zone and the sweep wick, not at the inducement
    assert st.stop < first.level and st.target == round(125.5 * (1 - 0.003), 2)  # just below the range high
    assert st.rr and st.rr > 1


def test_no_poi_means_no_inducement():
    res, _ = _run(_series(TAIL), [])
    assert not any(i.labelled for i in res.inducements)
    assert not res.setups
    assert res.current.state == "no_poi"


def test_states_waiting_and_missed():
    # bounce from the higher low, never sweeps it, and runs to a new high = missed
    tail = [(121, 121.5, 120.0, 120.5), (120.5, 122.5, 120.3, 122), (122, 124, 121.5, 123.8), (123.8, 127, 123.5, 126.8)]
    res, _ = _run(_series(tail), [_Ob()])
    assert res.setups[0].state in ("missed", "waiting_sweep")
    assert any("Don't chase" in w or "not inducement" in w for w in res.warnings) or res.setups[0].state == "waiting_sweep"
    # swept but not at the zone yet
    tail2 = TAIL[:4]
    res2, _ = _run(_series(tail2), [_Ob()])
    assert res2.setups[0].state == "swept_waiting_poi"
    assert any("not the entry" in w for w in res2.warnings)


def test_min_signs_param():
    res, _ = _run(_series(TAIL), [_Ob()], InducementParams(min_signs=5))
    assert all(not i.labelled or i.score == 5 for i in res.inducements)


def test_example_in_inr():
    e = inducement_example()
    early, patient = e["rows"]
    assert early["result_r"] == -1 and early["shares"] == 333 and early["position"] <= 500_000  # fits the 50% cap
    assert patient["result_r"] == 4 and patient["shares"] == 166 and patient["result_rupees"] == 39840


def test_gate_refuses_buy_into_unswept_inducement():
    d = SimulatedDataProvider()
    g = RiskGate(DemoBroker(d, 1_000_000), d)
    ltp = d.quote("SBIN").ltp
    base = dict(entry=ltp, stop=round(ltp * 0.97, 2), targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)
    bait = g.create_plan(TradePlan(symbol="SBIN", inducement_level=round(ltp * 0.99, 2), **base))
    o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=bait.id))
    assert o.status.value == "REJECTED" and "inducement" in o.message
    ok = g.create_plan(TradePlan(symbol="SBIN", inducement_level=round(ltp * 1.02, 2), **base))
    assert g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=ok.id)).status.value == "FILLED"


def test_api():
    c = TestClient(app)
    j = c.post("/api/analysis", json={"symbol": "SBIN", "interval": "1d"}).json()
    ind = j["inducement"]
    assert len(ind["checklist"]) == 5
    for i in ind["inducements"]:
        if i["labelled"]:
            assert any(s["key"] == "better_zone_beyond" and s["met"] for s in i["signs"])
    for s in ind["setups"]:
        if s["state"] == "entry":
            assert s["entry_index"] >= s["poi_index"] >= s["swept_index"]  # a wick into the zone and a close back out can be one candle
            assert s["stop"] < s["poi_bottom"] if s["direction"] == "bullish" else s["stop"] > s["poi_top"]
    for s in j["confluence"]["setups"]:
        if s["inducement_swept"] is False:
            assert any("Looks like inducement" in r for r in s["reducers"])
    assert c.get("/api/risk/location").json()["inducement"]["rows"][1]["result_r"] == 4
    assert c.post("/api/analysis", json={"symbol": "SBIN", "interval": "4h", "inducement": {"min_signs": 3}}).status_code == 200
