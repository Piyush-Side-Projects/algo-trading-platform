"""Zerodha Kite Connect over HTTPS, read-only plus price alerts. Nothing here places, modifies or cancels an order:
there is deliberately no method for /orders POST/PUT/DELETE or GTT.

Daily login (Zerodha requires a manual login every day; the password / TOTP are never automated):
  1. GET /api/kite/login (in the app, behind Cloudflare Access) redirects to
     https://kite.zerodha.com/connect/login?v=3&api_key=...&redirect_params=state=<nonce>
  2. Piyush logs in on Zerodha's page; Zerodha redirects to the app's /api/kite/callback with request_token.
  3. The callback checks the nonce and exchanges the token: POST /session/token with
     checksum = sha256(api_key + request_token + api_secret). The access token is kept in DynamoDB until it expires
     (6 AM IST the next day).
"""
from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = "https://api.kite.trade"
LOGIN = "https://kite.zerodha.com/connect/login"


class KiteError(RuntimeError):
    def __init__(self, message: str, status: int = 0, error_type: str = "") -> None:
        super().__init__(message)
        self.status, self.error_type = status, error_type


class TokenExpired(KiteError):
    """403 TokenException: the day's session is over; a fresh login is needed."""


def checksum(api_key: str, request_token: str, api_secret: str) -> str:
    return hashlib.sha256((api_key + request_token + api_secret).encode()).hexdigest()


def login_url(api_key: str, state: str) -> str:
    return f"{LOGIN}?" + urllib.parse.urlencode({"v": "3", "api_key": api_key, "redirect_params": f"state={state}"})


class KiteClient:
    def __init__(self, api_key: str, access_token: str | None = None, transport=None) -> None:
        self.api_key, self.access_token = api_key, access_token
        self._transport = transport or _urllib_transport

    def _call(self, method: str, path: str, form: dict[str, Any] | list[tuple[str, Any]] | None = None,
              query: list[tuple[str, Any]] | None = None, auth: bool = True) -> Any:
        headers = {"X-Kite-Version": "3"}
        if auth:
            headers["Authorization"] = f"token {self.api_key}:{self.access_token}"
        url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
        body = urllib.parse.urlencode(form).encode() if form is not None else None
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        status, payload = self._transport(method, url, headers, body)
        if status >= 400 or payload.get("status") == "error":
            msg, etype = payload.get("message") or f"HTTP {status}", payload.get("error_type") or ""
            raise (TokenExpired if etype == "TokenException" or status == 403 else KiteError)(msg, status, etype)
        return payload.get("data")

    # ---- session ----
    def exchange(self, request_token: str, api_secret: str) -> dict:
        return self._call("POST", "/session/token", {"api_key": self.api_key, "request_token": request_token,
                                                      "checksum": checksum(self.api_key, request_token, api_secret)}, auth=False)

    def profile(self) -> dict:
        return self._call("GET", "/user/profile")

    # ---- read-only account ----
    def orders(self) -> list[dict]:
        return self._call("GET", "/orders")

    def trades(self) -> list[dict]:
        return self._call("GET", "/trades")

    def positions(self) -> dict:
        return self._call("GET", "/portfolio/positions")

    def holdings(self) -> list[dict]:
        return self._call("GET", "/portfolio/holdings")

    def margins(self) -> dict:
        return self._call("GET", "/user/margins")

    # ---- price alerts (no orders) ----
    def alerts(self) -> list[dict]:
        return self._call("GET", "/alerts") or []

    def create_alert(self, name: str, symbol: str, operator: str, price: float, exchange: str = "NSE") -> dict:
        return self._call("POST", "/alerts", {"name": name, "type": "simple", "lhs_exchange": exchange, "lhs_tradingsymbol": symbol,
                                               "lhs_attribute": "LastTradedPrice", "operator": operator, "rhs_type": "constant",
                                               "rhs_constant": f"{price:.2f}"})

    def modify_alert(self, uuid: str, name: str, symbol: str, operator: str, price: float, exchange: str = "NSE") -> dict:
        return self._call("PUT", f"/alerts/{uuid}", {"name": name, "type": "simple", "lhs_exchange": exchange,
                                                     "lhs_tradingsymbol": symbol, "lhs_attribute": "LastTradedPrice",
                                                     "operator": operator, "rhs_type": "constant", "rhs_constant": f"{price:.2f}"})

    def delete_alerts(self, uuids: list[str]) -> None:
        if uuids:
            self._call("DELETE", "/alerts", query=[("uuid", u) for u in uuids])


def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return res.status, json.load(res)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except json.JSONDecodeError:
            return e.code, {"status": "error", "message": f"HTTP {e.code}"}
    except (urllib.error.URLError, TimeoutError) as e:
        raise KiteError(f"Kite unreachable: {e}")
