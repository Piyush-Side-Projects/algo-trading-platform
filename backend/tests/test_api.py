from fastapi.testclient import TestClient

from app.api import deps
from app.main import app

client = TestClient(app)


def setup_function():
    deps.broker().reset()


def test_health_no_live_trading():
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and r["live_trading"] is False


def test_watchlist_and_history():
    assert len(client.get("/api/watchlist").json()) > 0
    candles = client.get("/api/history/TCS?bars=50").json()
    assert len(candles) == 50 and all(c["low"] <= c["close"] <= c["high"] for c in candles)


def test_strategies_listed():
    names = {s["name"] for s in client.get("/api/strategies").json()}
    assert {"sma_crossover", "rsi_reversion"} <= names


def test_backtest_runs():
    for name in ("sma_crossover", "rsi_reversion"):
        r = client.post("/api/backtest", json={"symbol": "INFY", "strategy": name, "bars": 400})
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["equity_curve"]) == 400 and body["final_equity"] > 0


def test_unknown_strategy_400():
    assert client.post("/api/backtest", json={"symbol": "INFY", "strategy": "nope"}).status_code == 400


def test_buy_sell_roundtrip_through_the_risk_gate():
    ltp = next(q["ltp"] for q in client.get("/api/watchlist").json() if q["symbol"] == "SBIN")
    bare = client.post("/api/broker/orders", json={"symbol": "SBIN", "side": "BUY", "quantity": 10}).json()
    assert bare["status"] == "REJECTED" and "plan" in bare["message"]  # no written plan: refused by the gate
    plan = client.post("/api/broker/plans", json={"symbol": "SBIN", "entry": ltp, "stop": round(ltp * 0.97, 2),
                                                  "targets": [{"price": round(ltp * 1.09, 2), "close_pct": 100}],
                                                  "setup_grade": "B", "checklist_done": True}).json()
    buy = client.post("/api/broker/orders", json={"symbol": "sbin", "side": "BUY", "quantity": 10, "plan_id": plan["id"]}).json()
    assert buy["status"] == "FILLED" and buy["symbol"] == "SBIN"
    assert client.get("/api/broker/positions").json()[0]["quantity"] == 10
    assert client.post("/api/broker/orders", json={"symbol": "SBIN", "side": "SELL", "quantity": 11}).json()["status"] == "REJECTED"
    assert client.post("/api/broker/orders", json={"symbol": "SBIN", "side": "SELL", "quantity": 10, "exit_reason": "target"}).json()["status"] == "FILLED"
    j = client.get("/api/broker/journal").json()
    assert len(j["entries"]) == 1 and j["entries"][0]["plan_id"] == plan["id"]
    assert client.get("/api/broker/positions").json() == []
    f = client.get("/api/broker/funds").json()
    assert abs(f["equity"] - 1_000_000) < 1e-6


def test_limit_order_rests_and_cancels():
    plan = client.post("/api/broker/plans", json={"symbol": "TCS", "entry": 1.0, "stop": 0.9, "targets": [{"price": 1.3, "close_pct": 100}],
                                                  "setup_grade": "A", "checklist_done": True}).json()
    o = client.post("/api/broker/orders", json={"symbol": "TCS", "side": "BUY", "quantity": 1, "order_type": "LIMIT",
                                                "limit_price": 1.0, "plan_id": plan["id"]}).json()
    assert o["status"] == "OPEN"
    assert client.delete(f"/api/broker/orders/{o['id']}").json()["status"] == "CANCELLED"
