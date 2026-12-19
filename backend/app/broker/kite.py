"""Zerodha Kite Connect adapter, read-only.

Kite Connect Personal (free) gives orders, trades, positions, holdings and funds. A session needs Piyush's manual
login once a day (Zerodha does not allow automating the password or TOTP): the login redirect returns a
request_token, which is exchanged with the API secret for that day's access_token.

Not wired yet: `KiteAccount` reports "Kite not connected" and every read raises BrokerNotConnected, so the app
shows empty states and never invents data. Wiring it means implementing `_get` (GET https://api.kite.trade<path>
with headers `X-Kite-Version: 3` and `Authorization: token <api_key>:<access_token>`) and the daily token
exchange. The `*_from_kite` functions below already map Kite's JSON to our models.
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
                   average_price=float(d["average_price"]), last_price=float(d["last_price"]), pnl=float(d.get("pnl") or 0))


def funds_from_kite(d: dict) -> AccountFunds:
    eq = d.get("equity", d)
    return AccountFunds(cash=float(eq["available"]["live_balance"]), used=float(eq["utilised"]["debits"]), net=float(eq["net"]))


class KiteAccount(BrokerAccount):
    name = "kite"

    def __init__(self, api_key: str | None = None, access_token: str | None = None) -> None:
        self.api_key, self.access_token = api_key, access_token

    def _get(self, path: str) -> dict | list:
        raise BrokerNotConnected("Kite not connected: the adapter is not wired yet")

    def status(self) -> AccountStatus:
        return AccountStatus(broker=self.name, connected=False,
                             message="Kite not connected. Orders, positions and holdings appear here once the Kite login is wired.")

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
