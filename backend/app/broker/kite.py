"""Zerodha Kite Connect adapter, read-only.

Kite Connect Personal (free) gives orders, trades, positions, holdings and funds. A session needs Piyush's manual
login once a day (Zerodha does not allow automating the password or TOTP): the login redirect returns a
request_token, which is exchanged with the API secret for that day's access_token.

The session comes from app/kite/session.py: the daily login link (/api/kite/login) stores that day's access token
in DynamoDB until 6 AM IST. Without a valid session, `status()` says so (with the login link) and every read raises
BrokerNotConnected, so the app shows empty states and never invents data.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.broker.base import (AccountFunds, AccountStatus, BrokerAccount, BrokerNotConnected, BrokerOrder, BrokerPosition, Fill,
                             Holding)
from app.core.models import Side

IST = timezone(timedelta(hours=5, minutes=30))


def _ts(v) -> datetime | None:
    """Kite timestamps are IST wall-clock strings like '2026-12-19 10:15:03'."""
    if not v:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=IST)
    return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)


def order_from_kite(d: dict) -> BrokerOrder:
    return BrokerOrder(order_id=str(d["order_id"]), symbol=d["tradingsymbol"], exchange=d.get("exchange", "NSE"),
                       side=Side(d["transaction_type"]), order_type=d.get("order_type", ""), product=d.get("product", ""),
                       quantity=int(d.get("quantity") or 0), filled_quantity=int(d.get("filled_quantity") or 0),
                       price=d.get("price") or None, trigger_price=d.get("trigger_price") or None,
                       average_price=d.get("average_price") or None, status=d.get("status", ""),
                       status_message=d.get("status_message"), placed_at=_ts(d.get("order_timestamp")))


def fill_from_kite(d: dict) -> Fill:
    return Fill(trade_id=str(d["trade_id"]), order_id=str(d["order_id"]), symbol=d["tradingsymbol"], exchange=d.get("exchange", "NSE"),
                side=Side(d["transaction_type"]), quantity=int(d["quantity"]), price=float(d["average_price"]),
                product=d.get("product", "CNC"), filled_at=_ts(d.get("fill_timestamp") or d.get("exchange_timestamp")))


def position_from_kite(d: dict) -> BrokerPosition:
    return BrokerPosition(symbol=d["tradingsymbol"], exchange=d.get("exchange", "NSE"), product=d.get("product", ""),
                          quantity=int(d["quantity"]), average_price=float(d["average_price"]),
                          last_price=float(d["last_price"]), pnl=float(d.get("pnl") or 0))


def holding_from_kite(d: dict) -> Holding:
    return Holding(symbol=d["tradingsymbol"], exchange=d.get("exchange", "NSE"),
                   quantity=int(d.get("quantity") or 0) + int(d.get("t1_quantity") or 0),
                   average_price=float(d["average_price"]), last_price=float(d["last_price"]), pnl=float(d.get("pnl") or 0),
                   sold_today=int(d.get("used_quantity") or 0))


def funds_from_kite(d: dict) -> AccountFunds:
    eq = d.get("equity", d)
    return AccountFunds(cash=float(eq["available"]["live_balance"]), used=float(eq["utilised"]["debits"]), net=float(eq["net"]))


class KiteAccount(BrokerAccount):
    name = "kite"
    LOGIN_PATH = "/api/kite/login"

    def __init__(self, store=None, transport=None) -> None:
        self._store, self._transport = store, transport

    @property
    def store(self):
        from app.cloud.store import get_store
        return self._store or get_store()

    def _get(self, path: str) -> dict | list:
        from app.cloud.secrets import MissingSecret
        from app.kite import session
        from app.kite.client import KiteError

        try:
            return session.guarded(self.store, lambda k: k._call("GET", path), transport=self._transport)
        except session.NotLoggedIn as e:
            raise BrokerNotConnected(str(e))
        except (MissingSecret, KiteError) as e:
            raise BrokerNotConnected(f"Kite: {e}")

    def status(self) -> AccountStatus:
        from app.kite import session

        s = session.current(self.store)
        if not s:
            return AccountStatus(broker=self.name, connected=False, login_url=self.LOGIN_PATH,
                                 message="No Kite login today. Log in once a day to see orders, positions and holdings.")
        return AccountStatus(broker=self.name, connected=True, user=s.get("user_id"), login_url=self.LOGIN_PATH,
                             message=f"Logged in until {s['expires'][11:16]} IST tomorrow." if s.get("expires") else "Logged in.")

    def orders(self) -> list[BrokerOrder]:
        return [order_from_kite(d) for d in self._get("/orders")]  # type: ignore[union-attr]

    def trades(self) -> list[Fill]:
        return [fill_from_kite(d) for d in self._get("/trades")]  # type: ignore[union-attr]

    def positions(self) -> list[BrokerPosition]:
        return [position_from_kite(d) for d in self._get("/portfolio/positions")["net"]]  # type: ignore[index,call-overload]

    def holdings(self) -> list[Holding]:
        return [holding_from_kite(d) for d in self._get("/portfolio/holdings")]  # type: ignore[union-attr]

    def funds(self) -> AccountFunds:
        return funds_from_kite(self._get("/user/margins"))  # type: ignore[arg-type]
