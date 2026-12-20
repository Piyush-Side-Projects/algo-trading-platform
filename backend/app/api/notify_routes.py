"""Telegram linking and web-push subscriptions (the phone / iPad app). Behind the Access check like all of /api."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from app.cloud.secrets import MissingSecret
from app.cloud.store import Store, get_store
from app.config import settings
from app.notify import push, telegram

router = APIRouter(prefix="/api")


def _tg(fn):
    try:
        return fn()
    except MissingSecret as e:
        raise HTTPException(503, str(e))
    except telegram.TelegramError as e:
        raise HTTPException(502, f"Telegram: {e}")


@router.get("/telegram/status")
def telegram_status(store: Store = Depends(get_store)) -> dict[str, Any]:
    """Linked or not; while not linked, also picks up a "/start <code>" sent since the link was opened."""
    st = store.get("TELEGRAM", "STATE") or {}
    if not st.get("chat_id"):
        try:
            telegram.check_link(store)
        except (MissingSecret, telegram.TelegramError) as e:
            return {"linked": False, "name": None, "error": str(e)}
        st = store.get("TELEGRAM", "STATE") or {}
    return {"linked": bool(st.get("chat_id")), "name": st.get("name")}


@router.get("/telegram/link")
def telegram_link(store: Store = Depends(get_store)):
    """Opens a one-time t.me link to the bot: press Start there, then open /api/telegram/status (or wait for the next
    scheduled run) to finish linking."""
    return RedirectResponse(_tg(lambda: telegram.start_link(store)), status_code=302)


@router.post("/telegram/test")
def telegram_test(store: Store = Depends(get_store)) -> dict[str, bool]:
    a = {"kind": "digest", "title": "Test message", "body": "Telegram alerts from the trading app work."}
    return {"sent": _tg(lambda: telegram.send_alert(store, a, settings.ui_origin))}


@router.get("/push/key")
def push_key(store: Store = Depends(get_store)) -> dict[str, str]:
    return {"public_key": push.vapid_keys(store)[1]}


class Subscribe(BaseModel):
    subscription: dict[str, Any]
    device: str = ""


@router.post("/push/subscribe")
def push_subscribe(req: Subscribe, store: Store = Depends(get_store)) -> dict[str, str]:
    try:
        return {"id": push.subscribe(store, req.subscription, req.device)}
    except ValueError as e:
        raise HTTPException(400, str(e))


class Unsubscribe(BaseModel):
    endpoint: str


@router.post("/push/unsubscribe")
def push_unsubscribe(req: Unsubscribe, store: Store = Depends(get_store)) -> dict[str, bool]:
    push.unsubscribe(store, req.endpoint)
    return {"ok": True}


@router.post("/push/test")
def push_test(store: Store = Depends(get_store)) -> dict[str, int]:
    a = {"kind": "digest", "title": "Test notification", "body": "Push alerts from the trading app work.", "id": "test"}
    return {"delivered": push.send_alert(store, a, settings.ui_origin)}
