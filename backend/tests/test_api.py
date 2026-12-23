from fastapi.testclient import TestClient

from app.api import deps
from app.main import app

client = TestClient(app)


def setup_function():
    deps.gate().reset()


def test_health_reports_kite_and_no_order_placement():
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and r["broker"] == "kite" and r["broker_connected"] is False and r["places_orders"] is False


def test_watchlist_and_history():
    assert len(client.get("/api/watchlist").json()) > 0
    candles = client.get("/api/history/TCS?bars=50").json()
    assert len(candles) == 50 and all(c["low"] <= c["close"] <= c["high"] for c in candles)


def test_kite_not_connected_shows_no_made_up_rows():
    k = client.get("/api/kite").json()
    assert k["status"]["connected"] is False and "Kite login" in k["status"]["message"]
    assert k["status"]["login_url"] == "/api/kite/login"
    assert k["orders"] == k["trades"] == k["positions"] == k["holdings"] == [] and k["funds"] is None
    s = client.post("/api/kite/sync").json()
    assert s["connected"] is False and s["new_fills"] == 0 and s["check_ins"] == []
    assert client.get("/api/calls/positions").json() == []
    assert client.get("/api/check-ins").json() == []
    assert client.post("/api/check-ins/nope", json={"emotion": "calm"}).status_code == 404


def test_no_order_endpoints():
    for path in ("/api/broker/orders", "/api/orders", "/api/kite/orders"):
        assert client.post(path, json={"symbol": "TCS", "side": "BUY", "quantity": 1}).status_code in (404, 405)


def test_no_account_value_without_kite():
    k = client.get("/api/kite").json()
    assert k["status"]["connected"] is False and k["account_value"] is None and k["funds"] is None
    m = client.get("/api/report").json()["metrics"]
    assert m["portfolio_value"] is None


def test_risk_settings_round_trip():
    r = client.get("/api/risk").json()
    assert r["params"]["risk_pct"] == 1.0 and r["status"]["blocked"] is False
    p = {**r["params"], "max_position_pct": 25}
    assert client.put("/api/risk", json=p).json()["params"]["max_position_pct"] == 25
    client.put("/api/risk", json={**p, "max_position_pct": 50})
    assert client.get("/api/risk/model-status").json()["risk_pct_now"] == 0.5


def test_watchlist_before_first_evening_run_is_empty_not_an_error():
    # On AWS the stored provider has no candles until the evening job runs; the UI must not read that as offline.
    from app.data import get_provider

    app.dependency_overrides[deps.data_provider] = lambda: get_provider("stored")
    try:
        r = TestClient(app).get("/api/watchlist")
    finally:
        app.dependency_overrides.pop(deps.data_provider, None)
    assert r.status_code == 200
    assert r.json() == []
