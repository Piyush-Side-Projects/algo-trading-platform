"""The old 7-step calls: when they were a buy (the Test tab still replays them), and the share count from the Kite balance."""
from types import SimpleNamespace as NS

from app.calls.sizing import KiteBalance, buy_order, rupees, size_buy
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


def test_rupees_use_indian_groups():
    assert [rupees(x) for x in (495, 11_000, 125_000.4, 12_345_678)] == ["₹495", "₹11,000", "₹1,25,000", "₹1,23,45,678"]
