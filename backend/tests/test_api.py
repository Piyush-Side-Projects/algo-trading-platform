from fastapi.testclient import TestClient

from app.api import deps
from app.main import app

client = TestClient(app)


def setup_function():
    deps.broker().reset()


def test_health_is_paper_only():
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


def test_paper_buy_sell_roundtrip():
    buy = client.post("/api/paper/orders", json={"symbol": "sbin", "side": "BUY", "quantity": 10}).json()
    assert buy["status"] == "FILLED" and buy["symbol"] == "SBIN"
    assert client.get("/api/paper/positions").json()[0]["quantity"] == 10
    assert client.post("/api/paper/orders", json={"symbol": "SBIN", "side": "SELL", "quantity": 11}).json()["status"] == "REJECTED"
    assert client.post("/api/paper/orders", json={"symbol": "SBIN", "side": "SELL", "quantity": 10}).json()["status"] == "FILLED"
    assert client.get("/api/paper/positions").json() == []
    f = client.get("/api/paper/funds").json()
    assert abs(f["equity"] - 1_000_000) < 1e-6


def test_limit_order_rests_and_cancels():
    o = client.post("/api/paper/orders", json={"symbol": "TCS", "side": "BUY", "quantity": 1,
                                               "order_type": "LIMIT", "limit_price": 0.01}).json()
    assert o["status"] == "OPEN"
    assert client.delete(f"/api/paper/orders/{o['id']}").json()["status"] == "CANCELLED"
