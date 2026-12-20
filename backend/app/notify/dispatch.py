"""Sends each new alert to Telegram and web push exactly once. The bell reads the same alerts from the API.

Called at the end of every scheduled Lambda (evening, morning, market). An alert is claimed with a conditional write
(field "sent" from unset to a time) before anything is sent, so two overlapping runs can't both send it.
"""
from __future__ import annotations

import logging

from app.cloud.secrets import MissingSecret
from app.cloud.store import Store, now_iso
from app.notify import push, telegram

log = logging.getLogger(__name__)


def deliver_pending(store: Store, ui_origin: str, tg_transport=None, push_sender=None, limit: int = 50) -> dict:
    from app.api.settings_routes import channel_allows, load

    out = {"sent": 0, "telegram": 0, "push": 0, "errors": []}
    prefs = load(store)  # Settings: channel and alert-type switches (the bell always gets every alert)
    try:
        telegram.check_link(store, transport=tg_transport)  # pick up a pending "/start <code>"
    except (MissingSecret, telegram.TelegramError) as e:
        out["errors"].append(f"telegram link: {e}")
    for a in reversed(store.alerts(limit=limit)):  # oldest first
        if a.get("sent") or not store.update_if("ALERT", a["sk"], "sent", None, now_iso()):
            continue
        out["sent"] += 1
        kind = a.get("kind", "")
        try:
            if channel_allows(prefs, "telegram", kind):
                out["telegram"] += telegram.send_alert(store, a, ui_origin, transport=tg_transport)
        except (MissingSecret, telegram.TelegramError) as e:
            out["errors"].append(f"telegram: {e}")
        try:
            if channel_allows(prefs, "push", kind):
                out["push"] += push.send_alert(store, a, ui_origin, sender=push_sender)
        except Exception as e:  # a push failure must not stop Telegram for the rest
            log.exception("push failed")
            out["errors"].append(f"push: {e}")
    return out
