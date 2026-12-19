"""The day's Kite session: start the login, finish it in the callback, hand out a client while it's valid.

The access token is stored in the DynamoDB state table (KITE / SESSION, encrypted at rest by DynamoDB) with its
expiry: Kite tokens die at 6 AM IST the next day. The login nonce (ONCE#kite-login#<nonce>) is written when the
login starts and must be presented, once, by the callback, so a stray or replayed redirect can't set a session.
"""
from __future__ import annotations

import secrets as pysecrets
from datetime import datetime, time, timedelta, timezone

from app.cloud.secrets import secret
from app.cloud.store import Store
from app.kite.client import KiteClient, TokenExpired, login_url

IST = timezone(timedelta(hours=5, minutes=30))
NONCE_MINUTES = 15


class NotLoggedIn(RuntimeError):
    pass


def expiry_after(now: datetime) -> datetime:
    """6 AM IST on the next day (or today, for a login made before 6 AM)."""
    local = now.astimezone(IST)
    six = datetime.combine(local.date(), time(6, 0), IST)
    return six if local < six else six + timedelta(days=1)


def start_login(store: Store) -> str:
    nonce = pysecrets.token_urlsafe(16)
    store.put({"pk": f"KITE#NONCE#{nonce}", "sk": "LOGIN", "ttl": int(datetime.now(timezone.utc).timestamp()) + NONCE_MINUTES * 60,
               "expires": (datetime.now(timezone.utc) + timedelta(minutes=NONCE_MINUTES)).isoformat()})
    return login_url(secret("kite/api_key"), nonce)


def finish_login(store: Store, request_token: str, state: str, transport=None, now: datetime | None = None) -> dict:
    """Exchange the request token. Raises PermissionError for an unknown, used or expired nonce."""
    now = now or datetime.now(timezone.utc)
    item = store.get(f"KITE#NONCE#{state}", "LOGIN") if state else None
    if not item or datetime.fromisoformat(item["expires"]) < now:
        raise PermissionError("This Kite login link has expired or was not started from the app. Start the login again.")
    if not store.update_if(f"KITE#NONCE#{state}", "LOGIN", "used", None, True):
        raise PermissionError("This Kite login link was already used. Start the login again.")
    api_key = secret("kite/api_key")
    data = KiteClient(api_key, transport=transport).exchange(request_token, secret("kite/api_secret"))
    session = {"pk": "KITE", "sk": "SESSION", "access_token": data["access_token"], "user_id": data.get("user_id"),
               "user_name": data.get("user_name"), "login_time": now.isoformat(), "expires": expiry_after(now).isoformat(),
               "ttl": int(expiry_after(now).timestamp()) + 86400}
    store.put(session)
    return {k: session[k] for k in ("user_id", "user_name", "expires")}


def current(store: Store, now: datetime | None = None) -> dict | None:
    s = store.get("KITE", "SESSION")
    if not s or datetime.fromisoformat(s["expires"]) <= (now or datetime.now(timezone.utc)):
        return None
    return s


def client(store: Store, transport=None) -> KiteClient:
    s = current(store)
    if not s:
        raise NotLoggedIn("Kite not logged in today: open the login link from the morning message.")
    return KiteClient(secret("kite/api_key"), s["access_token"], transport=transport)


def end_session(store: Store) -> None:
    """Called when Kite answers TokenException (logged out elsewhere, or expired early)."""
    s = store.get("KITE", "SESSION")
    if s:
        store.put({**s, "expires": datetime.now(timezone.utc).isoformat()})


def guarded(store: Store, fn, transport=None):
    """Run fn(client); on an expired token end the session so the app shows "not logged in" instead of erroring."""
    c = client(store, transport)
    try:
        return fn(c)
    except TokenExpired:
        end_session(store)
        raise NotLoggedIn("Kite session ended (expired or logged out). Log in again from the app.")
