"""App settings, saved in the state table (DynamoDB on AWS) so every device sees the same ones.

Appearance (theme, hide amounts) is also kept in the browser so the page paints right before the API answers.
Notification switches are read by the alert dispatcher (app/notify/dispatch.py): an alert always reaches the bell,
and goes to Telegram / web push only when that channel and that kind of alert are on. Risk settings live with the
risk gate (GET/PUT /api/risk) and are not repeated here.
"""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.cloud.store import Store, get_store, now_iso

router = APIRouter(prefix="/api")

# Alert kinds grouped the way the Settings screen shows them.
ALERT_GROUPS: dict[str, tuple[str, ...]] = {
    "entries": ("opportunity", "pick_check"),
    "management": ("manage_move_stop", "manage_book_partial", "manage_exit", "manage_stop", "manage_t1", "manage_final"),
    "fills": ("fill", "adopted", "closed_outside"),
    "multibagger": ("growth_buy", "growth_review", "growth_news", "growth_results", "growth_screen"),
    "kite_login": ("kite_login",),
    "digest": ("digest", "data"),
}


class AlertTypes(BaseModel):
    entries: bool = True  # a buy for the next open, or a stock that only waits for an open check
    management: bool = True  # change the stop-loss, book the partial, exit
    fills: bool = True  # new fills on Kite, holdings taken over
    multibagger: bool = True  # company news and results of the stocks on the lists
    kite_login: bool = True  # the 8:30 AM login reminder
    digest: bool = True  # evening scan summary and data warnings


class AppSettings(BaseModel):
    theme: Literal["light", "dark"] = "light"
    hide_amounts: bool = True
    push_enabled: bool = True
    telegram_enabled: bool = True
    alerts: AlertTypes = AlertTypes()


def load(store: Store) -> AppSettings:
    item = store.get("SETTINGS", "APP") or {}
    return AppSettings(**{k: v for k, v in item.items() if k in AppSettings.model_fields})


def channel_allows(s: AppSettings, channel: Literal["push", "telegram"], kind: str) -> bool:
    if not (s.push_enabled if channel == "push" else s.telegram_enabled):
        return False
    for group, kinds in ALERT_GROUPS.items():
        if kind in kinds:
            return getattr(s.alerts, group)
    return True


@router.get("/settings", response_model=AppSettings)
def get_settings(store: Store = Depends(get_store)):
    return load(store)


@router.put("/settings", response_model=AppSettings)
def put_settings(s: AppSettings, store: Store = Depends(get_store)):
    store.put({"pk": "SETTINGS", "sk": "APP", **s.model_dump(), "updated": now_iso()})
    return s
