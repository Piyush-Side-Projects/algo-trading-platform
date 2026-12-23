"""Buy alerts say how many shares to buy, from the real Kite balance, with the call panel's rules."""
from datetime import date
from types import SimpleNamespace as NS

from app.calls.sizing import KiteBalance, buy_order, rupees, size_buy
from app.cloud.candles import MemoryCandleStore
from app.cloud.store import MemoryStore
from app.jobs.evening import EveningJob
from app.risk.gate import RiskGate


def _res(last=500.0, **kw):
    s = NS(**{**dict(direction="bullish", passed=7, entry=498.0, stop=480.0, t1=520.0, final=560.0, outcome="open", plan_ready=False,
                     limit_entry=495.0, blocker=None), **kw})
    return NS(candles=[NS(close=last)], seven_stage=NS(current=s))


def test_buy_order_matches_the_panel():
    assert buy_order(_res()) == {"action": "buy", "price": 500.0, "why": ""}  # today's price, not the old fill
    assert buy_order(_res(passed=5, plan_ready=True))["action"] == "limit" and buy_order(_res(passed=5, plan_ready=True))["price"] == 495.0
    assert "under 2x" in buy_order(_res(last=530.0))["why"]
    assert buy_order(_res(outcome="t1_open"))["action"] == "wait"
    assert buy_order(_res(passed=5, blocker="No FVG in the zone."))["why"] == "No FVG in the zone."


def test_share_count_uses_the_kite_balance_cash_and_rules():
    g = RiskGate(None)
    # 88,600 x 0.5% (new model) = 443 risk; 20 a share -> 22
    assert size_buy(g, "TCS", 500, 480, KiteBalance(88_600, 50_000)) == (22, "")
    assert size_buy(g, "TCS", 500, 480, KiteBalance(88_600, 5_200)) == (10, "")  # free cash
    assert size_buy(g, "TCS", 500, 499, KiteBalance(88_600, 88_600)) == (88, "")  # 50% cap
    assert size_buy(g, "TCS", 500, 480, None)[0] is None and "Log in to Kite" in size_buy(g, "TCS", 500, 480, None)[1]
    assert size_buy(g, "TCS", 500, 480, KiteBalance(88_600, 100)) == (0, "Not enough free cash for one share.")
    assert size_buy(g, "TCS", 5000, 4500, KiteBalance(88_600, 88_600))[1].startswith("One share risks more")
    assert size_buy(g, "TCS", 500, 480, KiteBalance(88_600, 50_000, {"TCS"})) == (0, "You already hold it.")
    g.limits.record(g.clock(), -3.0)
    assert size_buy(g, "TCS", 500, 480, KiteBalance(88_600, 50_000))[0] == 0  # daily loss limit


ROW = {"symbol": "TCS", "stop": 480.0}


def _job(sizer=None):
    return EveningJob(MemoryStore(), MemoryCandleStore(), today=date(2026, 12, 23), sizer=sizer)


def test_rupees_use_indian_groups():
    assert [rupees(x) for x in (495, 11_000, 125_000.4, 12_345_678)] == ["₹495", "₹11,000", "₹1,25,000", "₹1,23,45,678"]


def test_alert_leads_with_the_rupee_amount_and_share_count():
    buy = {**ROW, "order": {"action": "buy", "price": 500.0, "why": ""}}
    t, b = _job(lambda *a: (22, "")).buy_text(buy)
    assert t == "Buy ₹11,000 of TCS: 22 shares at ₹500.00" and b == "Then set the stop-loss at ₹480.00 on Kite." and buy["shares"] == 22
    t, _ = _job(lambda *a: (1, "")).buy_text({**ROW, "order": {"action": "limit", "price": 495.0, "why": ""}})
    assert t == "Limit buy ₹495 of TCS: 1 share at ₹495.00"
    assert _job().buy_text(buy) == ("Buy TCS at ₹500.00", "Log in to Kite to see how much to buy.")
    assert _job(lambda *a: (0, "You already hold it.")).buy_text(buy) == ("TCS: don't buy now", "You already hold it.")
    assert _job().buy_text({**ROW, "order": {"action": "wait", "price": None, "why": "No FVG."}}) == ("TCS in the buy zone, not a buy yet", "No FVG.")

    def boom(*a):
        raise RuntimeError
    assert "could not be read" in _job(boom).buy_text(buy)[1]


def test_a_setup_alerts_again_when_it_becomes_a_buy_but_counts_once():
    from app.jobs import evening
    from tests.test_cloud import FakeFeeds
    order = {"action": "wait", "price": None, "why": "No FVG."}
    row = {"list": "opportunity", "reason": "x", "zone_low": 490.0, "zone_high": 505.0, "entry": 498.0, "stop": 480.0, "t1": 520.0,
           "final": 560.0, "final_tag": "PMH", "r_final": 3.1}
    feeds, store, candles = FakeFeeds(), MemoryStore(), MemoryCandleStore()

    class Job(evening.EveningJob):
        def scan_member(self, m, *a, **k):
            return {**row, "symbol": m["symbol"], "isin": m["isin"], "order": dict(order)}

    run = lambda: Job(store, candles, today=feeds.today(), sources=feeds.sources(), sizer=lambda *a: (22, "")).run()
    mine = lambda: [a["title"] for a in store.alerts() if a["kind"] == "opportunity" and a["symbol"] == "TCS"]
    run()
    assert mine() == ["TCS in the buy zone, not a buy yet"]
    order.update(action="buy", price=500.0, why="")
    run()
    run()
    assert mine() == ["Buy ₹11,000 of TCS: 22 shares at ₹500.00", "TCS in the buy zone, not a buy yet"]
    assert len([c for c in store.calls() if c["symbol"] == "TCS"]) == 1
