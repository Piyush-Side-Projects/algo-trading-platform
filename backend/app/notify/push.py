"""Web push to the installed app (PWA) on phone, iPad and desktop.

Keys: a VAPID key pair is generated on first use; the private key is saved as the SSM SecureString
/algo-trading/push/vapid_private_key and the public key is served to the browser by GET /api/push/key.
Each device that allows notifications posts its subscription (POST /api/push/subscribe); it is stored as
PUSH#SUB / <hash>. A subscription the push service reports gone (404 / 410) is deleted.

iPhone / iPad: Safari only delivers web push to a site added to the Home Screen (Share > Add to Home Screen) and
opened from that icon, on iOS / iPadOS 16.4 or later. Android Chrome and desktop browsers work from the browser.
"""
from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

from app.cloud.secrets import put_secret, secret
from app.cloud.store import Store, now_iso


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def vapid_keys(store: Store) -> tuple[str, str]:
    """(private key PEM, public application-server key, base64url). Generated once."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    pem = secret("push/vapid_private_key", required=False)
    if not pem:
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        put_secret("push/vapid_private_key", pem)
    key = serialization.load_pem_private_key(pem.encode(), None)
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return pem, _b64url(public)


def sub_id(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()[:24]


def subscribe(store: Store, subscription: dict[str, Any], device: str = "") -> str:
    if not str(subscription.get("endpoint", "")).startswith("https://") or not subscription.get("keys", {}).get("p256dh"):
        raise ValueError("Not a push subscription")
    sid = sub_id(subscription["endpoint"])
    store.put({"pk": "PUSH#SUB", "sk": sid, "subscription": json.dumps(subscription), "device": device[:80], "created": now_iso()})
    return sid


def unsubscribe(store: Store, endpoint: str) -> None:
    store.put({"pk": "PUSH#SUB", "sk": sub_id(endpoint), "gone": True})


def subscriptions(store: Store) -> list[dict]:
    return [s for s in store.query("PUSH#SUB") if not s.get("gone")]


def payload(a: dict, ui_origin: str) -> str:
    return json.dumps({"title": a["title"], "body": a.get("body", "")[:300], "kind": a.get("kind"), "id": a.get("id"),
                       "url": a.get("link") or ui_origin.rstrip("/") + "/?alert=" + str(a.get("id", ""))})


def send_alert(store: Store, a: dict, ui_origin: str, sender=None) -> int:
    """Push to every device; returns how many accepted it."""
    subs = subscriptions(store)
    if not subs:
        return 0
    pem, _ = vapid_keys(store)
    if sender is None:
        from py_vapid import Vapid
        from pywebpush import WebPushException, webpush

        vapid = Vapid.from_pem(pem.encode())

        def sender(info, data):
            try:
                webpush(info, data, vapid_private_key=vapid, vapid_claims={"sub": ui_origin.rstrip("/")}, ttl=6 * 3600)
                return 201
            except WebPushException as e:
                return e.response.status_code if e.response is not None else 0
    ok = 0
    for s in subs:
        status = sender(json.loads(s["subscription"]), payload(a, ui_origin))
        if status in (404, 410):  # the device unsubscribed or the app was removed
            store.put({**s, "gone": True})
        elif 200 <= status < 300:
            ok += 1
    return ok
