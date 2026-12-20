"""Kite login (daily, manual) and session status. The reads (orders, positions, holdings) come in the account view.

All of these sit behind the Cloudflare Access check like every other /api route, including the callback: Zerodha
redirects Piyush's own browser, which carries his Access login."""
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from app.cloud.secrets import MissingSecret
from app.cloud.store import Store, get_store
from app.kite import session
from app.kite.client import KiteError

router = APIRouter(prefix="/api/kite")


@router.get("/session")
def kite_session(store: Store = Depends(get_store)) -> dict:
    s = session.current(store)
    sync = store.get("KITE", "ALERTS") or {}
    return {"connected": bool(s), "user_id": s.get("user_id") if s else None, "user_name": s.get("user_name") if s else None,
            "expires": s.get("expires") if s else None, "login_path": "/api/kite/login",
            "price_alerts": {k: sync.get(k) for k in ("active", "created", "modified", "deleted", "skipped_for_limit", "synced")}}


@router.get("/login")
def kite_login(store: Store = Depends(get_store)):
    try:
        return RedirectResponse(session.start_login(store), status_code=302)
    except MissingSecret as e:
        return RedirectResponse(f"/?kite=error&reason={quote(str(e))}", status_code=302)


@router.get("/callback")
def kite_callback(request_token: str = "", status: str = "", state: str = "", store: Store = Depends(get_store)):
    if status != "success" or not request_token:
        return RedirectResponse(f"/?kite=error&reason={quote('Kite login was cancelled or failed.')}", status_code=302)
    try:
        session.finish_login(store, request_token, state)
    except (PermissionError, KiteError, MissingSecret) as e:
        return RedirectResponse(f"/?kite=error&reason={quote(str(e))}", status_code=302)
    return RedirectResponse("/?kite=connected", status_code=302)
