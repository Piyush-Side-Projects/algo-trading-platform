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
        self.margins = {"equity": {"net": 9e5, "available": {"live_balance": 958_800.0}, "utilised": {"debits": 0}}}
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
        if u.path == "/user/margins":
            return 200, {"status": "success", "data": self.margins}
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


class _Feed:
    """Last prices for the gate's ledger."""
    def history(self, symbol, interval="1d", bars=250):
        return []

    def quote(self, symbol):
        from app.core.models import Quote
        return Quote(symbol=symbol, ltp=4120.0, change=0, change_pct=0, ts=datetime(2026, 12, 18, tzinfo=IST))


def _tcs_chart(symbol):
    """Daily TCS chart with a complete 7-stage long setup; T1 (4,100) trades on the 17th."""
    from types import SimpleNamespace as NS

    from app.core.models import Candle
    d0 = datetime(2026, 12, 15, 9, 15, tzinfo=IST)
    rows = [(3890, 3920, 3880, 3900), (3900, 3950, 3890, 3940), (3940, 4130, 3930, 4110), (4110, 4140, 4090, 4120)]
    cs = [Candle(ts=d0 + timedelta(days=i), open=o, high=h, low=lo, close=c, volume=1000) for i, (o, h, lo, c) in enumerate(rows)]
    setup = NS(direction="bullish", entry=3900.0, stop=3800.0, t1=4100.0, final=4400.0, passed=7, first_failed=None)
    return NS(interval="1d", candles=cs, external=NS(swings=[], events=[]), seven_stage=NS(current=setup, rules_version="v1"))


def _desk(store, fake):
    from app.broker.kite import KiteAccount
    from app.calls.desk import TradeDesk
    from app.risk.gate import RiskGate
    return TradeDesk(KiteAccount(store, transport=fake), RiskGate(_Feed()), _tcs_chart, store)


def test_fills_are_saved_and_management_alerts_say_what_to_change_on_kite():
    store, fake = MemoryStore(), FakeKite()
    logged_in(store, fake)
    fake.trades = [{"trade_id": "T1", "order_id": "O1", "tradingsymbol": "TCS", "transaction_type": "BUY", "quantity": 10,
                    "average_price": 3901.5, "product": "CNC", "fill_timestamp": "2026-12-16 10:15:03"}]
    fake.positions = {"net": [{"tradingsymbol": "TCS", "product": "CNC", "quantity": 10, "average_price": 3901.5, "last_price": 4120.0}]}
    now = datetime(2026, 12, 18, 11, 0, tzinfo=IST)
    store.add_call({"symbol": "TCS", "kind": "entry", "model": "breakout", "as_of": "2026-12-15", "rule": "lead.weak50.nifty50", "exit_rule": "weak50",
                    "buy": {"rank": 1, "price": 3900.0, "stop": 3800.0, "highest": 4166.0, "final": 4900.0, "t1": 4100.0, "day": "2026-12-15"}})
    out = watch.poll(store, _desk(store, fake), now)
    assert out == {"new_fills": 1, "adopted": 0, "closed_outside": 0, "management_alerts": 0}
    by = {a["kind"]: a for a in store.alerts()}
    assert "stop-loss (SL or GTT) at ₹3,800.00" in by["fill"]["body"]
    assert [k for k in by if k.startswith("manage_")] == []  # up 2x the risk: nothing is sold and the stop-loss stays
    assert not any(m == "POST" and p.startswith(("/orders", "/gtt")) for m, p, _ in fake.calls)  # nothing changed on Kite

    # risk % is measured against the real account: 958,800 cash + 10 shares bought today at 4,120 = 10 lakh
    d1 = _desk(store, fake)
    assert next(iter(d1.gate.records.values())).risk_pct == round(1015 / 1_000_000 * 100, 4)

    # a fresh process (another Lambda) replays the saved trade: same plan, nothing booked or alerted twice
    d2 = _desk(store, fake)
    assert d2.gate.held("TCS") == 10 and d2.gate.open_plan_for("TCS").stop == 3800.0 and len(d2.pending) == 1
    again = watch.poll(store, d2, now)
    assert again["new_fills"] == 0 and again["management_alerts"] == 0


def test_old_trades_still_ask_to_book_half_and_move_the_stop():
    from app.calls.manage import PositionCall
    c = PositionCall(symbol="TCS", quantity=10, entry_quantity=10, avg_price=3900, ltp=4120, open_r=1, plan_id="p", stop=3900.0, action="book_partial",
                     headline="Book 5 shares at T1", detail="T1 traded.", book_quantity=5, rule="old")
    sold = c.model_copy(update={"action": "exit", "headline": "Sell all 10 shares at the next open", "exit_reason": "average", "rule": "breakout", "plan_id": "q"})
    store = MemoryStore()
    assert watch.management_alerts(store, [c, sold]) == 2 and watch.management_alerts(store, [c, sold]) == 0
    by = {a["kind"]: a["body"] for a in store.alerts()}
    assert "change the stop-loss to ₹3,900.00" in by["manage_book_partial"] and "Sell at the market open" in by["manage_exit"]


def test_market_hours():
    assert watch.in_market_hours(datetime(2026, 12, 18, 9, 15, tzinfo=IST))
    assert not watch.in_market_hours(datetime(2026, 12, 18, 9, 10, tzinfo=IST))
    assert not watch.in_market_hours(datetime(2026, 12, 19, 11, 0, tzinfo=IST))  # Saturday
    assert not watch.in_market_hours(datetime(2026, 12, 25, 11, 0, tzinfo=IST))  # Christmas, an NSE holiday


def test_market_calendar_matches_the_ui_copy_and_knows_2026():
    import json
    from pathlib import Path

    from app import market_calendar as mc
    root = Path(__file__).resolve().parents[2]
    assert json.loads((root / "frontend/src/nse-holidays.json").read_text()) == json.loads((root / "backend/app/data/nse_holidays.json").read_text())
    assert mc.known_year(2026) and len(mc._years()["2026"]) == 15
    assert mc.holiday(datetime(2026, 11, 10).date()) == "Diwali Balipratipada" and not mc.is_trading_day(datetime(2026, 11, 10).date())
    assert mc.is_open(datetime(2026, 12, 18, 15, 29, tzinfo=IST)) and not mc.is_open(datetime(2026, 12, 18, 15, 30, tzinfo=IST))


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


def test_fired_alerts_are_deleted_not_left_disabled():
    # Kite disables a simple alert once it fires; ours are deleted (and duplicates of one stock collapse to one).
    store, fake = MemoryStore(), FakeKite()
    logged_in(store, fake)
    fake.alerts = [{"uuid": "mine-off", "status": "disabled", "name": "my alert", "lhs_tradingsymbol": "ITC", "operator": ">=", "rhs_constant": 1},
                   {"uuid": "b1", "status": "disabled", "name": "algo BAJAJ-AUTO buy zone", "lhs_tradingsymbol": "BAJAJ-AUTO", "operator": "<=", "rhs_constant": 10325.72},
                   {"uuid": "b2", "status": "disabled", "name": "algo BAJAJ-AUTO buy zone", "lhs_tradingsymbol": "BAJAJ-AUTO", "operator": "<=", "rhs_constant": 10325.72},
                   {"uuid": "c1", "status": "enabled", "name": "algo CRISIL buy zone", "lhs_tradingsymbol": "CRISIL", "operator": "<=", "rhs_constant": 3911.99},
                   {"uuid": "c2", "status": "enabled", "name": "algo CRISIL buy zone", "lhs_tradingsymbol": "CRISIL", "operator": "<=", "rhs_constant": 3911.99}]
    assert session.guarded(store, watch.clear_triggered_alerts, transport=fake) == 2
    assert {a["uuid"] for a in fake.alerts} == {"mine-off", "c1", "c2"}  # Piyush's own disabled alert stays
    rows = [{"symbol": "CRISIL", "list": "radar", "zone_high": 3911.99}]
    out = session.guarded(store, lambda k: watch.sync_price_alerts(store, k, rows), transport=fake)
    assert out["deleted"] == 1 and out["created"] == 0
    assert sorted(a["uuid"] for a in fake.alerts) == ["c1", "mine-off"]
