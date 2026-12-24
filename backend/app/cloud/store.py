"""App state in one DynamoDB table (in memory for tests and local runs). Candles are NOT here: they are Parquet
files on S3 (app/cloud/candles.py). Every item has a partition key `pk` and a sort key `sk`, designed around the
queries the app makes, so nothing ever needs a table Scan:

  pk                         sk                       what
  SCAN#LATEST                STATE                    pointer to the last evening scan + its summary
  SCAN#<YYYY-MM-DD>          <SYMBOL>                 one Universe / Radar / Opportunity row
  CALL#<YYYY-MM>             <ts>#<SYMBOL>            trade calls (entry, management)
  ALERT                      <ts>#<id>                the bell, Telegram and push read these; read flag
  ONCE#<key>                 ONCE                     de-duplication marker (conditional put, expires)
  INSTRUMENT#<ISIN>          META                     symbol, name, sector, series, Kite / Upstox ids
  SYMBOL#<SYMBOL>            ISIN                     symbol -> ISIN lookup
  UNIVERSE                   STATE                    weekly filter result (members, exclusions, refresh date)
  INDEX                      nifty50 | nifty250 | ... members of an index, for the Test tab (jobs/backtest.py)
  EXTRA                      <SYMBOL>                 a stock outside the universe that was opened (an open position):
                                                      the evening job loads and updates its daily bars too
  QUALITY#<ISIN>             <interval>               data-quality flag of a candle series
  DAY#<YYYY-MM-DD>           RISK                     daily counters (R lost, trades), atomic increments
  DESK                       <ts>#<kind>              the trade desk's events: Kite fills with their plan, adopted
                                                      holdings, check-in answers, gate settings (app/calls/desk.py
                                                      replays them into trades, journal, R results and tilt state)
  GROWTH, GROWTHFIG, GROWTHPRICE, GROWTHNEWS, GROWTHSTATE   the Multibagger list (app/growth/book.py)

Writes that must not happen twice (an alert for the same setup, a counter bump on a retried job) use DynamoDB
conditional writes or atomic ADDs, so a retry or a double tap can't repeat them.
"""
from __future__ import annotations

import os
import time
import uuid
from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from typing import Any

ALERT_TTL_DAYS = 60
SCAN_TTL_DAYS = 120
ONCE_TTL_DAYS = 30
KEY_FIELDS = ("pk", "sk", "ttl")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sort_key() -> str:
    """Microsecond UTC time: newest-first queries keep the order items were written in."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def strip_keys(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in KEY_FIELDS}


class Store(ABC):
    # ---- primitives (per backend) ----
    @abstractmethod
    def put(self, item: dict[str, Any], only_if_new: bool = False) -> bool:
        """Write an item. With only_if_new, write only if pk/sk doesn't exist yet; returns False when it did."""

    @abstractmethod
    def get(self, pk: str, sk: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def query(self, pk: str, newest_first: bool = False, limit: int | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    def add(self, pk: str, sk: str, **deltas: float) -> dict[str, Any]:
        """Atomically add to numeric attributes (creating them at 0); returns the new values."""

    @abstractmethod
    def update_if(self, pk: str, sk: str, field: str, expected: Any, new: Any) -> bool:
        """Set field to `new` only if it currently equals `expected` (a state transition); False if it didn't."""

    # ---- de-duplication ----
    def once(self, key: str, days: int = ONCE_TTL_DAYS) -> bool:
        """True the first time `key` is seen (within `days`), False after that. Atomic."""
        return self.put({"pk": f"ONCE#{key}", "sk": "ONCE", "at": now_iso(), "ttl": int(time.time()) + days * 86400},
                        only_if_new=True)

    # ---- daily counters ----
    def add_day(self, day: date, **deltas: float) -> dict[str, Any]:
        """Atomic daily counters (e.g. r_lost, trades) for the risk gate's daily limits."""
        return self.add(f"DAY#{day.isoformat()}", "RISK", **deltas)

    # ---- scans ----
    def save_scan(self, as_of: str, rows: list[dict[str, Any]], summary: dict[str, Any]) -> None:
        ttl = int(time.time()) + SCAN_TTL_DAYS * 86400
        for r in rows:
            self.put({**r, "pk": f"SCAN#{as_of}", "sk": r["symbol"], "ttl": ttl})
        self.put({**summary, "pk": "SCAN#LATEST", "sk": "STATE", "as_of": as_of})

    def latest_scan(self) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        head = self.get("SCAN#LATEST", "STATE")
        if not head:
            return None, []
        return strip_keys(head), [strip_keys(r) for r in self.query(f"SCAN#{head['as_of']}")]

    # ---- calls ----
    def add_call(self, call: dict[str, Any]) -> dict[str, Any]:
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        item = {**call, "pk": f"CALL#{month}", "sk": f"{sort_key()}#{call['symbol']}", "id": uuid.uuid4().hex[:12],
                "created": now_iso()}
        self.put(item)
        return strip_keys(item)

    def calls(self, limit: int = 50, months: int = 2) -> list[dict[str, Any]]:
        """Newest first, from this month and the `months` - 1 before it."""
        m = datetime.now(timezone.utc).date().replace(day=1)
        out: list[dict[str, Any]] = []
        for _ in range(months):
            out += self.query(f"CALL#{m:%Y-%m}", newest_first=True, limit=limit - len(out))
            if len(out) >= limit:
                break
            m = (m - timedelta(days=1)).replace(day=1)
        return [strip_keys(c) for c in out]

    # ---- alerts ----
    def add_alert(self, kind: str, title: str, body: str, symbol: str | None = None, dedupe: str | None = None,
                  **extra: Any) -> dict[str, Any] | None:
        """Add an alert for the bell / Telegram / push. With `dedupe`, the same key never alerts twice (returns None)."""
        if dedupe and not self.once(f"alert#{dedupe}"):
            return None
        aid = uuid.uuid4().hex[:12]
        item = {**extra, "pk": "ALERT", "sk": f"{sort_key()}#{aid}", "id": aid, "kind": kind, "title": title, "body": body,
                "symbol": symbol, "read": False, "created": now_iso(), "ttl": int(time.time()) + ALERT_TTL_DAYS * 86400}
        self.put(item)
        return strip_keys(item)

    def alerts(self, limit: int = 50) -> list[dict[str, Any]]:
        return [{k: v for k, v in a.items() if k not in ("pk", "ttl")} for a in self.query("ALERT", newest_first=True, limit=limit)]

    def mark_alerts_read(self, ids: set[str] | None = None) -> int:
        """Mark the given alert ids read (all unread alerts when ids is None). Returns how many changed."""
        n = 0
        for a in self.alerts(limit=500):
            if not a.get("read") and (ids is None or a["id"] in ids):
                n += self.update_if("ALERT", a["sk"], "read", False, True)
        return n

    # ---- instruments (ISIN is the key; symbols can change) ----
    def save_instrument(self, isin: str, **fields: Any) -> None:
        old = self.get(f"INSTRUMENT#{isin}", "META") or {}
        item = {**old, **{k: v for k, v in fields.items() if v is not None}, "pk": f"INSTRUMENT#{isin}", "sk": "META", "isin": isin}
        self.put(item)
        if item.get("symbol"):
            self.put({"pk": f"SYMBOL#{item['symbol']}", "sk": "ISIN", "isin": isin})

    def instrument(self, isin: str) -> dict[str, Any] | None:
        item = self.get(f"INSTRUMENT#{isin}", "META")
        return strip_keys(item) if item else None

    def isin_for(self, symbol: str) -> str | None:
        item = self.get(f"SYMBOL#{symbol.upper()}", "ISIN")
        return item["isin"] if item else None

    # ---- universe and data quality ----
    def save_universe(self, state: dict[str, Any]) -> None:
        self.put({**state, "pk": "UNIVERSE", "sk": "STATE"})

    def add_extra(self, symbol: str) -> None:
        """Remember a stock outside the universe that the app needs bars for (once; a conditional put)."""
        self.put({"pk": "EXTRA", "sk": symbol.upper(), "added": now_iso()}, only_if_new=True)

    def extras(self) -> list[str]:
        return [i["sk"] for i in self.query("EXTRA")]

    def universe(self) -> dict[str, Any] | None:
        item = self.get("UNIVERSE", "STATE")
        return strip_keys(item) if item else None

    def set_quality(self, isin: str, interval: str, quality: dict[str, Any]) -> None:
        self.put({**quality, "pk": f"QUALITY#{isin}", "sk": interval, "updated": now_iso()})

    def quality(self, isin: str, interval: str) -> dict[str, Any] | None:
        item = self.get(f"QUALITY#{isin}", interval)
        return strip_keys(item) if item else None


def _without_empty(v: Any) -> Any:
    """Empty (None) fields are not stored, at any depth: DynamoStore does the same, so read them with .get()."""
    if isinstance(v, dict):
        return {k: _without_empty(x) for k, x in v.items() if x is not None}
    return [_without_empty(x) for x in v] if isinstance(v, list) else v


class MemoryStore(Store):
    """Dict-backed store for tests and local development (data is lost on restart)."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], dict[str, Any]] = {}

    def put(self, item: dict[str, Any], only_if_new: bool = False) -> bool:
        k = (item["pk"], item["sk"])
        if only_if_new and k in self.items:
            return False
        self.items[k] = _without_empty(item)
        return True

    def get(self, pk: str, sk: str) -> dict[str, Any] | None:
        item = self.items.get((pk, sk))
        return dict(item) if item else None

    def query(self, pk: str, newest_first: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
        rows = sorted((v for (p, _), v in self.items.items() if p == pk), key=lambda v: v["sk"], reverse=newest_first)
        return [dict(r) for r in rows[:limit]]

    def add(self, pk: str, sk: str, **deltas: float) -> dict[str, Any]:
        item = self.items.setdefault((pk, sk), {"pk": pk, "sk": sk})
        for f, d in deltas.items():
            item[f] = item.get(f, 0) + d
        return {f: item[f] for f in deltas}

    def update_if(self, pk: str, sk: str, field: str, expected: Any, new: Any) -> bool:
        item = self.items.get((pk, sk))
        if not item or item.get(field) != expected:
            return False
        item[field] = new
        return True


def _from_dynamo(v: Any) -> Any:
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, dict):
        return {k: _from_dynamo(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_from_dynamo(x) for x in v]
    return v


def _to_dynamo(v: Any) -> Any:
    if isinstance(v, float):
        return Decimal(str(v))
    if isinstance(v, dict):
        return {k: _to_dynamo(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_to_dynamo(x) for x in v]
    return v


class DynamoStore(Store):
    """The single DynamoDB table named by ALGO_STATE_TABLE (set by infra/terraform)."""

    def __init__(self, table: str | None = None, region: str | None = None) -> None:
        import boto3  # ships with the Lambda runtime

        db = boto3.resource("dynamodb", region_name=region or os.environ.get("AWS_REGION", "ap-south-1"))
        self.t = db.Table(table or os.environ["ALGO_STATE_TABLE"])

    def _conditional(self, fn, **kw) -> bool:
        try:
            fn(**kw)
            return True
        except self.t.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def put(self, item: dict[str, Any], only_if_new: bool = False) -> bool:
        kw: dict[str, Any] = {"Item": _to_dynamo(item)}
        if only_if_new:
            kw["ConditionExpression"] = "attribute_not_exists(pk)"
        return self._conditional(self.t.put_item, **kw)

    def get(self, pk: str, sk: str) -> dict[str, Any] | None:
        item = self.t.get_item(Key={"pk": pk, "sk": sk}).get("Item")
        return _from_dynamo(item) if item else None

    def query(self, pk: str, newest_first: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        kw: dict[str, Any] = {"KeyConditionExpression": Key("pk").eq(pk), "ScanIndexForward": not newest_first}
        out: list[dict[str, Any]] = []
        while True:
            if limit:
                kw["Limit"] = limit - len(out)
            res = self.t.query(**kw)
            out += [_from_dynamo(i) for i in res.get("Items", [])]
            if "LastEvaluatedKey" not in res or (limit and len(out) >= limit):
                return out
            kw["ExclusiveStartKey"] = res["LastEvaluatedKey"]

    def add(self, pk: str, sk: str, **deltas: float) -> dict[str, Any]:
        names = {f"#f{i}": f for i, f in enumerate(deltas)}
        values = {f":d{i}": _to_dynamo(float(d)) for i, d in enumerate(deltas.values())}
        expr = "ADD " + ", ".join(f"#f{i} :d{i}" for i in range(len(deltas)))
        res = self.t.update_item(Key={"pk": pk, "sk": sk}, UpdateExpression=expr, ExpressionAttributeNames=names,
                                 ExpressionAttributeValues=values, ReturnValues="UPDATED_NEW")
        return _from_dynamo(res["Attributes"])

    def update_if(self, pk: str, sk: str, field: str, expected: Any, new: Any) -> bool:
        kw: dict[str, Any] = {"Key": {"pk": pk, "sk": sk}, "UpdateExpression": "SET #f = :new", "ExpressionAttributeNames": {"#f": field}}
        if expected is None:  # "not set yet", and the item itself must exist
            kw["ConditionExpression"] = "attribute_exists(pk) AND attribute_not_exists(#f)"
            kw["ExpressionAttributeValues"] = {":new": _to_dynamo(new)}
        else:
            kw["ConditionExpression"] = "#f = :old"
            kw["ExpressionAttributeValues"] = {":new": _to_dynamo(new), ":old": _to_dynamo(expected)}
        return self._conditional(self.t.update_item, **kw)


@lru_cache
def get_store() -> Store:
    """DynamoDB when ALGO_STATE_TABLE is set (on AWS), otherwise one in-memory store per process."""
    return DynamoStore() if os.environ.get("ALGO_STATE_TABLE") else MemoryStore()
