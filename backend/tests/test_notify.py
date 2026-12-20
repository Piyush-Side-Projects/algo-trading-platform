"""Telegram linking and sending, web push subscriptions and delivery, the once-only dispatcher."""
import json

import pytest

from app.cloud.store import MemoryStore
from app.notify import dispatch, push, telegram

UI = "https://algo-trading-ui.pages.dev"


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("ALGO_TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.delenv("ALGO_SSM_PREFIX", raising=False)
    monkeypatch.delenv("ALGO_PUSH_VAPID_PRIVATE_KEY", raising=False)


class FakeTelegram:
    def __init__(self):
        self.sent: list[dict] = []
        self.updates: list[dict] = []

    def __call__(self, method, params):
        if method == "getMe":
            return {"username": "piyush_algo_bot"}
        if method == "getUpdates":
            off = params.get("offset", 0)
            return [u for u in self.updates if u["update_id"] >= off]
        if method == "sendMessage":
            self.sent.append(params)
            return {"message_id": len(self.sent)}
        raise AssertionError(method)


def msg(uid, text, chat=555, kind="private"):
    return {"update_id": uid, "message": {"text": text, "chat": {"id": chat, "type": kind, "first_name": "P"}}}


def test_telegram_links_only_the_chat_with_the_code():
    store, tg = MemoryStore(), FakeTelegram()
    url = telegram.start_link(store, transport=tg)
    assert url.startswith("https://t.me/piyush_algo_bot?start=")
    code = url.split("=", 1)[1]
    tg.updates = [msg(1, "/start wrongcode", chat=999), msg(2, f"/start {code}", chat=555), msg(3, f"/start {code}", chat=777)]
    linked = telegram.check_link(store, transport=tg)
    assert linked["chat_id"] == 555 and telegram.chat_id(store) == 555  # the reused code (chat 777) is ignored
    assert telegram.check_link(store, transport=tg) is None  # offset moved on: no re-processing


def test_dispatch_sends_each_alert_once_to_telegram_and_push():
    store, tg = MemoryStore(), FakeTelegram()
    store.put({"pk": "TELEGRAM", "sk": "STATE", "chat_id": 555})
    pushed = []
    push.subscribe(store, {"endpoint": "https://web.push.apple.com/abc", "keys": {"p256dh": "x", "auth": "y"}}, "iPad")
    push.subscribe(store, {"endpoint": "https://fcm.googleapis.com/gone", "keys": {"p256dh": "x", "auth": "y"}}, "old phone")

    def sender(info, data):
        pushed.append((info["endpoint"], json.loads(data)))
        return 410 if "gone" in info["endpoint"] else 201

    store.add_alert("opportunity", "TCS in the buy zone", "₹3,900–3,950 <b>", symbol="TCS")
    store.add_alert("kite_login", "Log in to Kite for today", "Tap", link=f"{UI}/api/kite/login")
    out = dispatch.deliver_pending(store, UI, tg_transport=tg, push_sender=sender)
    assert out["sent"] == 2 and out["telegram"] == 2 and out["push"] == 2 and not out["errors"]
    assert "&lt;b&gt;" in tg.sent[0]["text"]  # alert text is escaped for Telegram HTML
    assert tg.sent[1]["reply_markup"]["inline_keyboard"][0][0] == {"text": "Log in to Kite", "url": f"{UI}/api/kite/login"}
    assert len(push.subscriptions(store)) == 1  # the 410 device was dropped
    again = dispatch.deliver_pending(store, UI, tg_transport=tg, push_sender=sender)
    assert again["sent"] == 0 and len(tg.sent) == 2


def test_dispatch_without_telegram_still_pushes():
    store = MemoryStore()
    push.subscribe(store, {"endpoint": "https://web.push.apple.com/a", "keys": {"p256dh": "x", "auth": "y"}})
    store.add_alert("digest", "Evening scan", "No setups today.")
    out = dispatch.deliver_pending(store, UI, tg_transport=FakeTelegram(), push_sender=lambda i, d: 201)
    assert out["telegram"] == 0 and out["push"] == 1


def test_vapid_key_is_generated_once():
    store = MemoryStore()
    pem, pub = push.vapid_keys(store)
    assert pem.startswith("-----BEGIN PRIVATE KEY") and len(pub) == 87  # 65-byte uncompressed P-256 point, base64url
    assert push.vapid_keys(store) == (pem, pub)


def test_bad_subscription_rejected():
    with pytest.raises(ValueError):
        push.subscribe(MemoryStore(), {"endpoint": "http://insecure", "keys": {}})


def test_routes(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.notify_routes import router
    from app.cloud.store import get_store

    store, tg = MemoryStore(), FakeTelegram()
    monkeypatch.setattr(telegram, "call", lambda method, params=None, token=None, transport=None: tg(method, params or {}))
    app = FastAPI()
    app.dependency_overrides[get_store] = lambda: store
    app.include_router(router)
    c = TestClient(app, follow_redirects=False)
    r = c.get("/api/telegram/link")
    assert r.status_code == 302 and r.headers["location"].startswith("https://t.me/piyush_algo_bot?start=")
    assert c.get("/api/telegram/status").json()["linked"] is False
    tg.updates = [msg(1, "/start " + r.headers["location"].split("=", 1)[1])]
    assert c.get("/api/telegram/status").json() == {"linked": True, "name": "P"}
    assert len(c.get("/api/push/key").json()["public_key"]) == 87
    sub = {"endpoint": "https://fcm.googleapis.com/x", "keys": {"p256dh": "a", "auth": "b"}}
    assert c.post("/api/push/subscribe", json={"subscription": sub, "device": "phone"}).status_code == 200
    assert c.post("/api/push/subscribe", json={"subscription": {"endpoint": "nope"}}).status_code == 400


def test_settings_switch_channels_and_alert_types_but_the_bell_keeps_everything():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.settings_routes import router
    from app.cloud.store import get_store
    store, tg = MemoryStore(), FakeTelegram()
    store.put({"pk": "TELEGRAM", "sk": "STATE", "chat_id": 555})
    push.subscribe(store, {"endpoint": "https://web.push.apple.com/a", "keys": {"p256dh": "x", "auth": "y"}})
    app = FastAPI()
    app.dependency_overrides[get_store] = lambda: store
    app.include_router(router)
    c = TestClient(app)
    s = c.get("/api/settings").json()
    assert s["theme"] == "light" and s["push_enabled"] and s["telegram_enabled"] and s["alerts"]["management"]
    s.update(telegram_enabled=False, theme="dark")
    s["alerts"]["digest"] = False
    assert c.put("/api/settings", json=s).json()["theme"] == "dark"
    assert c.get("/api/settings").json()["telegram_enabled"] is False  # saved
    store.add_alert("manage_move_stop", "TCS: change the stop-loss", "…", symbol="TCS")
    store.add_alert("digest", "Evening scan", "No setups today.")
    out = dispatch.deliver_pending(store, UI, tg_transport=tg, push_sender=lambda i, d: 201)
    assert out["sent"] == 2 and out["telegram"] == 0 and out["push"] == 1  # Telegram off; digest not pushed
    assert len(store.alerts()) == 2  # both still in the bell
