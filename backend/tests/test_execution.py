"""Execution: order book, slippage walk, order-type advice, stop realism, stop clusters, thin periods."""
from datetime import datetime, timezone


from app.core.models import OrderRequest, Side
from app.data.simulated import SimulatedDataProvider
from app.execution.advisor import IST, Cluster, ExecParams, advise, gate_reason, period_at, stop_clusters, stop_in_cluster, stop_realism
from app.execution.orderbook import DepthProvider, Level, OrderBook, walk
from app.risk.gate import RiskGate
from app.risk.management import TargetLeg, TradePlan
from tests.helpers import submit

NOW = datetime(2026, 12, 16, 11, 0, tzinfo=IST)  # a Wednesday, regular session


def _book(asks, bids=None, last=64000.0):
    return OrderBook(symbol="X", ts=NOW, last=last, asks=[Level(price=p, qty=q) for p, q in asks],
                     bids=[Level(price=p, qty=q) for p, q in (bids or [])])


def test_slippage_walk():
    f = walk(_book([(64001, 0.5), (64005, 0.8), (64010, 0.7)]), "BUY", 2)
    assert f.avg_price == 64005.75 and f.unfilled == 0
    assert [lv.qty for lv in f.levels] == [0.5, 0.8, 0.7]
    assert f.slippage == 5.75 and f.slippage_total == 11.5


def test_walk_runs_out_of_book_and_sell_side():
    f = walk(_book([(101, 10)]), "BUY", 25, reference=100)
    assert f.filled == 10 and f.unfilled == 15
    s = walk(_book([], bids=[(99.9, 5), (99.5, 5)], last=100), "SELL", 10)
    assert s.avg_price == 99.7 and s.slippage == 0.3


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


class _Depth(DepthProvider):
    """A two-tick NSE book around the last price (wider when thin), standing in for Kite's market depth."""
    name = "test"

    def __init__(self, d):
        self.d = d

    def depth(self, symbol, thin=False):
        last, t = self.d.quote(symbol).ltp, 0.05 * (6 if thin else 1)
        return OrderBook(symbol=symbol, ts=NOW, last=last, asks=[Level(price=round(last + t, 2), qty=500)],
                         bids=[Level(price=round(last - t, 2), qty=500)])


def test_gate_refuses_market_buy_on_wide_spread_or_thin_period():
    d = SimulatedDataProvider()
    clock = [NOW.astimezone(timezone.utc)]
    g = RiskGate(d, clock=lambda: clock[0], equity=1_000_000)
    ltp = d.quote("SBIN").ltp
    base = dict(entry=ltp, stop=round(ltp * 0.97, 2), targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                setup_grade="B", checklist_done=True)
    g.depth = _Depth(d)
    g.exec_params = ExecParams(max_spread_pct=0.001)  # any real spread is "too wide"
    plan = g.create_plan(TradePlan(symbol="SBIN", **base))
    o = submit(g, OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=plan.id))
    assert o.status.value == "REJECTED" and "spread" in o.message
    g.exec_params = ExecParams(thin_market_rule=1)
    clock[0] = (NOW.replace(hour=9, minute=20)).astimezone(timezone.utc)
    o = submit(g, OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=plan.id))
    assert o.status.value == "REJECTED" and "first 15 minutes" in o.message
    clock[0] = NOW.astimezone(timezone.utc)  # regular session, tight simulated spread
    assert submit(g, OrderRequest(symbol="SBIN", side=Side.BUY, quantity=1, plan_id=plan.id)).status.value == "FILLED"


def test_gate_sizes_on_expected_stop_fill():
    d = SimulatedDataProvider()
    g = RiskGate(d, clock=lambda: NOW.astimezone(timezone.utc), equity=1_000_000)
    ltp = d.quote("SBIN").ltp
    stop = round(ltp * 0.97, 2)
    plan = g.create_plan(TradePlan(symbol="SBIN", entry=ltp, stop=stop, targets=[TargetLeg(price=round(ltp * 1.09, 2), close_pct=100)],
                                   setup_grade="B", checklist_done=True))
    full = int(10_000 // (ltp - stop))
    g.exec_params = ExecParams(size_for_slippage=1, stop_slippage_pct=0.5)
    o = submit(g, OrderRequest(symbol="SBIN", side=Side.BUY, quantity=full, plan_id=plan.id))
    assert o.status.value == "REJECTED" and "above 1R" in o.message
