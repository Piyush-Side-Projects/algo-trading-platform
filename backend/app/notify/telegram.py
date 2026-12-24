"""Telegram bot: the evening digest, opportunities, the Kite login link and management calls.

Setup (once): create a bot with @BotFather, put its token in SSM as /algo-trading/telegram/bot_token. Then in the app
open "Connect Telegram" (GET /api/telegram/link): it gives a t.me/<bot>?start=<code> link; tapping it and pressing
Start sends "/start <code>" to the bot, and the next check links that chat. Only the chat that sent the one-time
code is linked, so a stranger who finds the bot can't subscribe to the calls.
"""
from __future__ import annotations

import html
import json
import secrets as pysecrets
import time
import urllib.error
import urllib.request

from app.cloud.secrets import secret
from app.cloud.store import Store

API = "https://api.telegram.org/bot{token}/{method}"
LINK_MINUTES = 30
ICON = {"opportunity": "🟢", "pick_check": "🔍", "digest": "📊", "kite_login": "🔑", "fill": "🧾", "manage_stop": "🔴", "manage_t1": "🎯",
        "manage_final": "🏁", "data": "⚠️", "manage_book_partial": "🎯", "manage_move_stop": "🛡️", "manage_exit": "🔴",
        "adopted": "📥", "closed_outside": "📤",
        "growth_buy": "🟢", "growth_review": "🔴", "growth_news": "📰", "growth_results": "🧮", "growth_screen": "🔎"}


class TelegramError(RuntimeError):
    pass


def call(method: str, params: dict | None = None, token: str | None = None, transport=None) -> dict:
    token = token or secret("telegram/bot_token")
    url = API.format(token=token, method=method)
    body = json.dumps(params or {}).encode()
    if transport:
        return transport(method, params or {})
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            out = json.load(res)
    except urllib.error.HTTPError as e:
        try:
            out = json.load(e)
        except json.JSONDecodeError:
            raise TelegramError(f"Telegram HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise TelegramError(f"Telegram unreachable: {e}")
    if not out.get("ok"):
        raise TelegramError(out.get("description") or "Telegram error")
    return out.get("result")


def start_link(store: Store, transport=None) -> str:
    me = call("getMe", transport=transport)
    code = pysecrets.token_urlsafe(12).replace("-", "").replace("_", "")[:16]
    store.put({"pk": f"TELEGRAM#CODE#{code}", "sk": "LINK", "ttl": int(time.time()) + LINK_MINUTES * 60,
               "expires": int(time.time()) + LINK_MINUTES * 60})
    return f"https://t.me/{me['username']}?start={code}"


def check_link(store: Store, transport=None) -> dict | None:
    """Read the bot's recent messages; link the chat that sent a valid "/start <code>"."""
    state = store.get("TELEGRAM", "STATE") or {}
    params = {"timeout": 0, "allowed_updates": ["message"]}
    if state.get("offset"):
        params["offset"] = state["offset"]
    updates = call("getUpdates", params, transport=transport) or []
    linked = None
    for u in updates:
        state["offset"] = u["update_id"] + 1
        msg = u.get("message") or {}
        text = (msg.get("text") or "").strip()
        if not text.startswith("/start ") or (msg.get("chat") or {}).get("type") != "private":
            continue
        code = text.split(" ", 1)[1].strip()
        item = store.get(f"TELEGRAM#CODE#{code}", "LINK")
        if item and item["expires"] > time.time() and store.update_if(f"TELEGRAM#CODE#{code}", "LINK", "used", None, True):
            linked = {"chat_id": msg["chat"]["id"], "name": msg["chat"].get("first_name") or msg["chat"].get("username")}
            state.update(linked)
            call("sendMessage", {"chat_id": linked["chat_id"], "text": "Linked. Calls and alerts from the trading app will arrive here."},
                 transport=transport)
    store.put({**state, "pk": "TELEGRAM", "sk": "STATE"})
    return linked


def chat_id(store: Store) -> int | None:
    return (store.get("TELEGRAM", "STATE") or {}).get("chat_id")


def format_alert(a: dict) -> str:
    text = f"{ICON.get(a.get('kind', ''), '•')} <b>{html.escape(a['title'])}</b>\n{html.escape(a.get('body') or '')}"
    return text[:4000]


def send_alert(store: Store, a: dict, ui_origin: str, transport=None) -> bool:
    cid = chat_id(store)
    if not cid:
        return False
    link = a.get("link") or ui_origin.rstrip("/") + "/?alert=" + str(a.get("id", ""))
    label = "Log in to Kite" if a.get("kind") == "kite_login" else "Open the app"
    call("sendMessage", {"chat_id": cid, "text": format_alert(a), "parse_mode": "HTML", "disable_web_page_preview": True,
                         "reply_markup": {"inline_keyboard": [[{"text": label, "url": link}]]}}, transport=transport)
    return True
