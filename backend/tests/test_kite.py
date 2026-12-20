"""Kite login flow, read-only client, price-alert sync, fills and management alerts (no network: fake transport)."""
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.kite_routes import router as kite_router
from app.cloud.store import MemoryStore, get_store
from app.kite import session, watch
from app.kite.client import KiteClient, KiteError, TokenExpired, checksum

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture(autouse=True)
def kite_keys(monkeypatch):
    monkeypatch.setenv("ALGO_KITE_API_KEY", "key123")
    monkeypatch.setenv("ALGO_KITE_API_SECRET", "secret456")


class FakeKite:
    """Records every call; answers like api.kite.trade."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.alerts: list[dict] = []
        self.trades: list[dict] = []
        self.positions = {"net": []}
        self.holdings: list[dict] = []
        self.expired = False

    def __call__(self, method, url, headers, body):
        u = urlparse(url)
        form = {k: v[0] for k, v in parse_qs(body.decode()).items()} if body else {}
        self.calls.append((method, u.path, form))
        if u.path == "/session/token":
            assert form["checksum"] == checksum("key123", form["request_token"], "secret456")
            return 200, {"status": "success", "data": {"access_token": "tok", "user_id": "AB1234", "user_name": "P"}}
        assert headers["Authorization"] == "token key123:tok" and headers["X-Kite-Version"] == "3"
        if self.expired:
            return 403, {"status": "error", "error_type": "TokenException", "message": "Token expired"}
        if u.path == "/alerts" and method == "GET":
            return 200, {"status": "success", "data": self.alerts}
        if u.path == "/alerts" and method == "POST":
            a = {"uuid": f"u{len(self.alerts)}", "status": "enabled", "name": form["name"], "lhs_tradingsymbol": form["lhs_tradingsymbol"],
                 "operator": form["operator"], "rhs_constant": float(form["rhs_constant"])}
            self.alerts.append(a)
            return 200, {"status": "success", "data": a}
        if u.path.startswith("/alerts/") and method == "PUT":
            uid = u.path.split("/")[-1]
            for a in self.alerts:
                if a["uuid"] == uid:
                    a["rhs_constant"] = float(form["rhs_constant"])
            return 200, {"status": "success", "data": {}}
        if u.path == "/alerts" and method == "DELETE":
            gone = set(parse_qs(u.query)["uuid"])
            self.alerts = [a for a in self.alerts if a["uuid"] not in gone]
            return 200, {"status": "success", "data": None}
        if u.path == "/trades":
            return 200, {"status": "success", "data": self.trades}
        if u.path == "/portfolio/positions":
            return 200, {"status": "success", "data": self.positions}
        if u.path == "/portfolio/holdings":
            return 200, {"status": "success", "data": self.holdings}
        return 404, {"status": "error", "message": "no route"}


def logged_in(store, fake):
    url = session.start_login(store)
    q = parse_qs(urlparse(url).query)
    assert q["api_key"] == ["key123"] and q["v"] == ["3"]
    state = parse_qs(q["redirect_params"][0])["state"][0]
    session.finish_login(store, "req1", state, transport=fake)
    return state


def test_login_flow_and_nonce_is_single_use():
    store, fake = MemoryStore(), FakeKite()
    state = logged_in(store, fake)
    s = session.current(store)
    assert s["access_token"] == "tok" and s["user_id"] == "AB1234"
    with pytest.raises(PermissionError):  # replaying the same redirect
        session.finish_login(store, "req1", state, transport=fake)
    with pytest.raises(PermissionError):  # a redirect the app never started
        session.finish_login(store, "req2", "made-up", transport=fake)


def test_session_expires_at_6am_ist():
    late = datetime(2026, 12, 18, 21, 0, tzinfo=IST)
    assert session.expiry_after(late) == datetime(2026, 12, 19, 6, 0, tzinfo=IST)
    early = datetime(2026, 12, 18, 5, 0, tzinfo=IST)
    assert session.expiry_after(early) == datetime(2026, 12, 18, 6, 0, tzinfo=IST)
    store = MemoryStore()
    store.put({"pk": "KITE", "sk": "SESSION", "access_token": "t", "expires": late.isoformat()})
    assert session.current(store, now=late - timedelta(minutes=1)) and not session.current(store, now=late)


def test_expired_token_ends_session():
    store, fake = MemoryStore(), FakeKite()
    logged_in(store, fake)
    fake.expired = True
    with pytest.raises(session.NotLoggedIn):
        session.guarded(store, lambda k: k.trades(), transport=fake)
    assert session.current(store) is None


def test_client_has_no_order_methods():
    c = KiteClient("k", "t")
    for name in ("place_order", "modify_order", "cancel_order", "place_gtt"):
        assert not hasattr(c, name)
    with pytest.raises(KiteError):
        KiteClient("k", "t", transport=lambda *a: (500, {"status": "error", "message": "boom"})).orders()
    with pytest.raises(TokenExpired):
        KiteClient("k", "t", transport=lambda *a: (403, {"status": "error", "error_type": "TokenException"})).orders()


def test_price_alert_sync_creates_updates_and_removes_only_ours():
    store, fake = MemoryStore(), FakeKite()
    logged_in(store, fake)
    fake.alerts = [{"uuid": "mine", "status": "enabled", "name": "my nifty alert", "lhs_tradingsymbol": "NIFTY 50", "operator": ">=", "rhs_constant": 1},
                   {"uuid": "old", "status": "enabled", "name": "algo SBIN buy zone", "lhs_tradingsymbol": "SBIN", "operator": "<=", "rhs_constant": 700},
                   {"uuid": "move", "status": "enabled", "name": "algo TCS buy zone", "lhs_tradingsymbol": "TCS", "operator": "<=", "rhs_constant": 3900}]
    rows = [{"symbol": "TCS", "list": "radar", "zone_high": 3950.0, "passed": 4},
            {"symbol": "INFY", "list": "radar", "zone_high": 1500.5, "passed": 3},
            {"symbol": "ITC", "list": "opportunity", "zone_high": 400.0}]
    out = session.guarded(store, lambda k: watch.sync_price_alerts(store, k, rows), transport=fake)
    assert out == {"created": 1, "modified": 1, "deleted": 1, "active": 2, "skipped_for_limit": 0}
    by = {a["lhs_tradingsymbol"]: a for a in fake.alerts}
    assert set(by) == {"NIFTY 50", "TCS", "INFY"}  # Piyush's own alert untouched, SBIN removed, ITC (already in zone) none
    assert by["TCS"]["rhs_constant"] == 3950.0 and by["INFY"]["operator"] == "<="
    # second run: nothing to change
    again = session.guarded(store, lambda k: watch.sync_price_alerts(store, k, rows), transport=fake)
    assert again["created"] == again["modified"] == again["deleted"] == 0


def test_alert_limit_leaves_room():
    store, fake = MemoryStore(), FakeKite()
    logged_in(store, fake)
    fake.alerts = [{"uuid": f"m{i}", "status": "enabled", "name": f"mine {i}", "lhs_tradingsymbol": f"S{i}", "operator": ">=", "rhs_constant": 1}
                   for i in range(445)]
    rows = [{"symbol": f"R{i}", "list": "radar", "zone_high": 100.0 + i} for i in range(20)]
    out = session.guarded(store, lambda k: watch.sync_price_alerts(store, k, rows), transport=fake)
    assert out["active"] == 5 and out["skipped_for_limit"] == 15  # 500 - 50 kept free - 445 of Piyush's own


def test_fills_and_management_alerts_once():
    store, fake = MemoryStore(), FakeKite()
    logged_in(store, fake)
    store.add_call({"symbol": "TCS", "kind": "entry", "entry": 3900.0, "stop": 3800.0, "t1": 4100.0, "final": 4400.0})
    fake.trades = [{"trade_id": "T1", "order_id": "O1", "tradingsymbol": "TCS", "transaction_type": "BUY", "quantity": 10,
                    "average_price": 3901.5, "product": "CNC", "fill_timestamp": "2026-12-18 10:15:03"}]
    fake.positions = {"net": [{"tradingsymbol": "TCS", "quantity": 10, "last_price": 4120.0}]}
    now = datetime(2026, 12, 18, 11, 0, tzinfo=IST)
    out = session.guarded(store, lambda k: watch.poll(store, k, now), transport=fake)
    assert out == {"new_fills": 1, "management_alerts": 1, "held": 1}
    kinds = [a["kind"] for a in store.alerts()]
    assert "fill" in kinds and "manage_t1" in kinds and "manage_stop" not in kinds
    journal = store.query("JOURNAL#2026-12")
    assert journal[0]["check_in"] == "pending" and journal[0]["price"] == 3901.5
    again = session.guarded(store, lambda k: watch.poll(store, k, now), transport=fake)
    assert again["new_fills"] == 0 and again["management_alerts"] == 0


def test_market_hours():
    assert watch.in_market_hours(datetime(2026, 12, 18, 9, 15, tzinfo=IST))
    assert not watch.in_market_hours(datetime(2026, 12, 18, 9, 10, tzinfo=IST))
    assert not watch.in_market_hours(datetime(2026, 12, 19, 11, 0, tzinfo=IST))  # Saturday


def test_morning_link_once_a_day():
    store = MemoryStore()
    d = datetime(2026, 12, 18, tzinfo=IST).date()
    a = watch.morning(store, "https://algo-trading-ui.pages.dev", d)
    assert a["link"] == "https://algo-trading-ui.pages.dev/api/kite/login"
    assert watch.morning(store, "https://algo-trading-ui.pages.dev", d) is None


def test_routes_redirects(monkeypatch):
    store = MemoryStore()
    app = FastAPI()
    app.dependency_overrides[get_store] = lambda: store
    app.include_router(kite_router)
    c = TestClient(app, follow_redirects=False)
    assert c.get("/api/kite/session").json()["connected"] is False
    r = c.get("/api/kite/login")
    assert r.status_code == 302 and r.headers["location"].startswith("https://kite.zerodha.com/connect/login?")
    state = parse_qs(parse_qs(urlparse(r.headers["location"]).query)["redirect_params"][0])["state"][0]
    fake = FakeKite()
    monkeypatch.setattr("app.kite.client._urllib_transport", fake)
    ok = c.get("/api/kite/callback", params={"request_token": "rq", "status": "success", "state": state, "action": "login"})
    assert ok.headers["location"] == "/?kite=connected"
    assert c.get("/api/kite/session").json()["connected"] is True
    bad = c.get("/api/kite/callback", params={"request_token": "rq", "status": "success", "state": state})
    assert bad.headers["location"].startswith("/?kite=error")
    json.dumps(c.get("/api/kite/session").json())  # serialisable, no token in it
    assert "tok" not in c.get("/api/kite/session").text


def test_kite_account_reads_through_the_session():
    from app.broker.kite import KiteAccount

    store, fake = MemoryStore(), FakeKite()
    acct = KiteAccount(store=store, transport=fake)
    assert acct.status().connected is False
    logged_in(store, fake)
    fake.holdings = [{"tradingsymbol": "TCS", "quantity": 2, "t1_quantity": 0, "average_price": 4000, "last_price": 4100, "pnl": 200}]
    assert acct.status().connected is True and acct.status().user == "AB1234"
    assert acct.holdings()[0].symbol == "TCS"
