"""Video 27: order book, slippage walk, order-type advice, stop realism, stop clusters, thin periods."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.broker.demo import DemoBroker
from app.core.models import OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.execution.advisor import IST, Cluster, ExecParams, advise, example, gate_reason, period_at, stop_clusters, stop_in_cluster, stop_realism
from app.execution.orderbook import Level, OrderBook, SimulatedDepth, walk
from app.main import app
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan

NOW = datetime(2026, 12, 16, 11, 0, tzinfo=IST)  # a Wednesday, regular session


def _book(asks, bids=None, last=64000.0):
    return OrderBook(symbol="X", ts=NOW, last=last, asks=[Level(price=p, qty=q) for p, q in asks],
                     bids=[Level(price=p, qty=q) for p, q in (bids or [])])


def test_slippage_walk_matches_video():
    f = walk(_book([(64001, 0.5), (64005, 0.8), (64010, 0.7)]), "BUY", 2)
    assert f.avg_price == 64005.75 and f.unfilled == 0
    assert [lv.qty for lv in f.levels] == [0.5, 0.8, 0.7]
    assert f.slippage == 5.75 and f.slippage_total == 11.5


def test_walk_runs_out_of_book_and_sell_side():
    f = walk(_book([(101, 10)]), "BUY", 25, reference=100)
    assert f.filled == 10 and f.unfilled == 15
    s = walk(_book([], bids=[(99.9, 5), (99.5, 5)], last=100), "SELL", 10)
    assert s.avg_price == 99.7 and s.slippage == 0.3


def test_spread_and_simulated_depth():
    b = _book([(100.1, 10)], bids=[(99.9, 10)], last=100)
    assert b.spread == 0.2 and round(b.spread_pct, 3) == 0.2
    d = SimulatedDataProvider()
    normal, thin = SimulatedDepth(d).depth("SBIN"), SimulatedDepth(d).depth("SBIN", thin=True)
    assert normal.best_bid < normal.last < normal.best_ask
    assert thin.spread_pct > normal.spread_pct and sum(lv.qty for lv in thin.asks) < sum(lv.qty for lv in normal.asks)
    assert all(round(lv.price / 0.05, 6).is_integer() for lv in normal.asks)  # NSE tick


def test_periods():
    p = ExecParams(event_dates=["2026-12-17"])
    at = lambda h, m, day=16: period_at(datetime(2026, 12, day, h, m, tzinfo=IST), p)
    assert at(9, 5).key == "pre_open" and at(9, 20).key == "opening" and at(9, 31).key == "regular"
    assert at(15, 20).key == "closing" and at(16, 0).key == "closed" and at(11, 0, day=19).key == "closed"  # Saturday
    ev = at(11, 0, day=17)
    assert ev.key == "regular" and ev.thin and ev.event_day
    assert not at(11, 0).thin


def test_advice_limit_vs_market():
    p = ExecParams()
    tight = _book([(100.05, 5000)], bids=[(99.95, 5000)], last=100)
    assert advise("X", "BUY", 100, NOW, p, tight).recommended == "MARKET"
    assert advise("X", "BUY", 100, NOW, p, tight, entry=99.5, stop=98).recommended == "LIMIT"  # planned level
    wide = _book([(100.5, 5000)], bids=[(99.5, 5000)], last=100)
    a = advise("X", "BUY", 100, NOW, p, wide)
    assert a.recommended == "LIMIT" and a.checklist[0].passed is False
    assert advise("X", "BUY", 100, NOW, p, None).recommended == "LIMIT"  # no depth feed
    early = NOW.replace(hour=9, minute=20)
    assert advise("X", "BUY", 100, early, p, tight).recommended == "LIMIT"


def test_stop_realism():
    p = ExecParams(stop_slippage_pct=0.1, gap_slippage_pct=2.0)
    s = stop_realism(100.0, 95.0, p, one_r=10_000)
    assert s.expected_fill == 94.91 and s.worst_fill == 93.1  # 0.1% / 2% of the trigger
    assert s.expected_risk_r == 1.019 and s.worst_risk_r == 1.38
    assert s.shares_planned == 2000 and s.shares_slippage_aware == 1962
    assert stop_realism(100.0, 95.0, p, event=True).expected_fill == 93.1


def test_stop_clusters_from_pools():
    class P:
        def __init__(self, side, level, status="active"):
            self.side, self.level, self.status, self.kind, self.touches, self.significance = side, level, status, "equal", 2, "major"
    cl = stop_clusters([P("sell_side", 6350), P("buy_side", 6580), P("sell_side", 6000, "swept")], 6400, 0.3)
    assert [c.side for c in cl] == ["sell_stops", "buy_stops"]
    assert cl[0].zone_low == 6330.95 and cl[0].zone_high == 6350
    assert isinstance(stop_in_cluster(6340, 6360, cl), Cluster)  # beginner's stop sits in the crowd
    assert stop_in_cluster(6290, 6360, cl) is None


def test_gate_reason_rules():
    wide = _book([(100.5, 10)], bids=[(99.5, 10)], last=100)
    p = ExecParams()
    assert "spread" in gate_reason(NOW, p, wide, True)
    assert gate_reason(NOW, p, wide, False) is None  # limit orders pass
    assert gate_reason(NOW.replace(hour=9, minute=20), p, None, True) is None  # advise only by default
    assert "slippage" in gate_reason(NOW.replace(hour=9, minute=20), ExecParams(thin_market_rule=1), None, True)


def test_gate_refuses_market_buy_on_wide_spread_or_thin_period():
    d = SimulatedDataProvider()
    clock = [NOW.astimezone(timezone.utc)]
    g = RiskGate(DemoBroker(d, 1_000_000), d, clock=lambda: clock[0])
    ltp = d.quote("SBIN").ltp
    base = dict(entry=ltp, stop=round(ltp * 0.97, 2), targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)
    g.depth = SimulatedDepth(d)
    g.exec_params = ExecParams(max_spread_pct=0.001)  # any real spread is "too wide"
    plan = g.create_plan(TradePlan(symbol="SBIN", **base))
    o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=plan.id))
    assert o.status.value == "REJECTED" and "spread" in o.message
    g.exec_params = ExecParams(thin_market_rule=1)
    clock[0] = (NOW.replace(hour=9, minute=20)).astimezone(timezone.utc)
    o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=plan.id))
    assert o.status.value == "REJECTED" and "first 15 minutes" in o.message
    clock[0] = NOW.astimezone(timezone.utc)  # regular session, tight simulated spread
    assert g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=plan.id)).status.value == "FILLED"


def test_example_in_inr():
    e = example()
    beg, aware = e["rows"]
    assert beg["result_r"] == -1 and beg["shares_for_1r"] == 1000 and beg["shares"] == 370  # 50% cap binds on a ₹10 stop
    assert aware["result_r"] == 3 and aware["shares"] == 142 and aware["result_rupees"] == 29820
    assert e["slippage"]["original"]["fill"]["avg_price"] == 64005.75
    assert e["slippage"]["nse"]["fill"]["avg_price"] == 1500.2875 and e["slippage"]["nse"]["fill"]["slippage_total"] == 575


def test_api():
    c = TestClient(app)
    assert any(s["name"] == "max_spread_pct" for s in c.get("/api/execution/params").json())
    j = c.post("/api/execution/check", json={"symbol": "SBIN", "quantity": 50}).json()
    assert j["book"]["source"] == "simulated" and len(j["advice"]["checklist"]) == 5
    j2 = c.post("/api/execution/check", json={"symbol": "SBIN", "depth": "none", "entry": 500, "stop": 480}).json()
    assert j2["book"] is None and j2["advice"]["recommended"] == "LIMIT" and j2["advice"]["stop"]["trigger"] == 480
    w = c.post("/api/execution/walk", json={"quantity": 2, "reference": 64000,
                                            "levels": [{"price": 64001, "qty": 0.5}, {"price": 64005, "qty": 0.8}, {"price": 64010, "qty": 0.7}]}).json()
    assert w["avg_price"] == 64005.75
    ex = c.get("/api/execution/example").json()
    assert ex["slippage"]["original"]["fill"]["avg_price"] == 64005.75 and ex["rows"][1]["shares"] == 142
    st = c.get("/api/execution/status").json()
    assert st["gate_depth"] == "none" and st["thin_market_rule"] == 0
    assert c.put("/api/execution/settings", json={"params": {"thin_market_rule": 0}, "depth": "none"}).status_code == 200


def test_gate_sizes_on_expected_stop_fill():
    d = SimulatedDataProvider()
    g = RiskGate(DemoBroker(d, 1_000_000), d, clock=lambda: NOW.astimezone(timezone.utc))
    ltp = d.quote("SBIN").ltp
    stop = round(ltp * 0.97, 2)
    plan = g.create_plan(TradePlan(symbol="SBIN", entry=ltp, stop=stop, targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                                   setup_grade="B", checklist_done=True))
    full = int(10_000 // (ltp - stop))
    g.exec_params = ExecParams(size_for_slippage=1, stop_slippage_pct=0.5)
    o = g.place_order(OrderRequest(symbol="SBIN", side=Side.BUY, quantity=full, plan_id=plan.id))
    assert o.status.value == "REJECTED" and "above 1R" in o.message
