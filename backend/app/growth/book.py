"""The Multibagger list in the state store. Each kind of item has one writer, so jobs and taps never overwrite each other:

  pk            sk             written by
  GROWTH        <SYMBOL>       the list: stage, note, hand checks (the app; the screen adds and drops its own finds, which are not on the list yet)
  GROWTHFIG     <SYMBOL>       figures from the results (figures.py)
  GROWTHFILED   <SYMBOL>       checks answered by its filings (filings.py)
  GROWTHPRICE   <SYMBOL>       the evening price check (daily.py)
  GROWTHNEWS    <time>#<id>    a filing about a listed or held stock (news.py), or a hard fall (daily.py)
  CATALYST      <time>#<id>    a deal, order or approval filed by any scanned stock (catalysts.py)
  GROWTHSTATE   SCREEN | NEWS | DUE#<SYMBOL>   how far the screen is, when the feeds were read, results waiting to be read

Stages: found (the search came across it: kept apart, nothing is read or loaded for it) -> watching (on the list: news, results and
prices are followed) or dropped. A buy alert also needs all hand checks ticked.
Whether a stock is held is not stored: it comes from the Kite trades.
"""
from __future__ import annotations

import time
from typing import Any, Literal

from app.cloud.store import Store, now_iso, strip_keys
from app.growth.seed import DROP, KEEP, SEED

Stage = Literal["found", "watching", "dropped"]
LIST, FIGURES, FILED, PRICE, NEWS, STATE = "GROWTH", "GROWTHFIG", "GROWTHFILED", "GROWTHPRICE", "GROWTHNEWS", "GROWTHSTATE"
NEWS_TTL_DAYS = 400

# What the figures can't show. All have to be ticked, by him or by its filings (filings.py), before there is a buy alert.
HAND_CHECKS = [
    ("debt", "Debt is under half of equity, and profit covers interest more than 4 times", "Balance sheet"),
    ("pledge", "Promoters have pledged no shares", "Shareholding"),
    ("bills", "Unpaid customer bills and unsold stock grow no faster than sales", "Balance sheet"),
    ("one_off", "No one-time gain in the last results", "Quarterly results"),
    ("auditor", "The auditor had no objections to the yearly accounts", "Annual report"),
    ("related", "Deals with the promoters' other firms are under 10% of sales", "Annual report"),
]


def listed(store: Store) -> list[dict[str, Any]]:
    """Every stock, search finds and dropped ones too. The first read fills it with the ten companies Piyush sent."""
    rows = store.query(LIST)
    if not rows:
        for s in SEED:
            add(store, s["symbol"], by="you", **{k: v for k, v in s.items() if k != "symbol"})
        rows = store.query(LIST)
    if any(r["stage"] == "found" and (r["sk"] in KEEP or r["sk"] in DROP) for r in rows) and store.once("growth#review#2026-12-24", days=3650):
        _review(store, rows)
        rows = store.query(LIST)
    return [strip_keys(r) for r in rows]


def _review(store: Store, rows: list[dict[str, Any]]) -> None:
    """Once: the closer look of 24 Dec 2026. What he has dropped or approved himself stays as it is."""
    for r in rows:
        if r["stage"] != "found":
            continue
        if r["sk"] in KEEP:
            hand, note = KEEP[r["sk"]]
            change(store, r["sk"], stage="watching", note=note, hand=sorted({*hand, *(r.get("hand") or [])}))
        elif r["sk"] in DROP:
            change(store, r["sk"], stage="dropped", dropped_by="review", note=DROP[r["sk"]])


def checked(row: dict[str, Any], filed: dict[str, Any] | None = None) -> bool:
    """Every hand check is ticked by him or answered well by a filing. `filed`: the stock's FILED item."""
    good = {k for k, c in ((filed or {}).get("checks") or {}).items() if c["ok"]}
    return {k for k, _, _ in HAND_CHECKS} <= {*(row.get("hand") or []), *good}


def followed(store: Store) -> dict[str, dict[str, Any]]:
    return {r["symbol"]: r for r in listed(store) if r["stage"] == "watching"}


def get(store: Store, symbol: str) -> dict[str, Any] | None:
    r = store.get(LIST, symbol)
    return strip_keys(r) if r else None


def add(store: Store, symbol: str, by: str, stage: Stage = "found", name: str = "", note: str = "", hand: list[str] | None = None) -> bool:
    """False when it is known already (it then stays as it is)."""
    new = store.put({"pk": LIST, "sk": symbol, "symbol": symbol, "name": name, "stage": stage, "note": note, "hand": hand or [], "by": by,
                     "added": now_iso()}, only_if_new=True)
    if new and stage == "watching":
        store.add_extra(symbol)  # the evening job loads and updates its daily prices
    return new


def change(store: Store, symbol: str, **fields: Any) -> dict[str, Any]:
    row = {**(store.get(LIST, symbol) or {}), **fields, "changed": now_iso()}
    store.put(row)
    if row["stage"] == "watching":
        store.add_extra(symbol)
    return strip_keys(row)


def by_symbol(store: Store, pk: str) -> dict[str, dict[str, Any]]:
    return {r["sk"]: strip_keys(r) for r in store.query(pk)}


def save(store: Store, pk: str, sk: str, data: dict[str, Any]) -> None:
    store.put({**data, "pk": pk, "sk": sk})


def state(store: Store, sk: str) -> dict[str, Any]:
    return strip_keys(store.get(STATE, sk) or {})


def add_news(store: Store, item: dict[str, Any], key: str) -> bool:
    """False when this filing is stored already: the same feed is read many times a day."""
    return store.put({**item, "pk": NEWS, "sk": f"{item['at']}#{key}", "id": f"{item['at']}#{key}",
                      "ttl": int(time.time()) + NEWS_TTL_DAYS * 86400}, only_if_new=True)


def news(store: Store, limit: int = 400) -> dict[str, list[dict[str, Any]]]:
    """Symbol -> its filings, newest first."""
    out: dict[str, list[dict[str, Any]]] = {}
    for n in store.query(NEWS, newest_first=True, limit=limit):
        out.setdefault(n["symbol"], []).append(strip_keys(n))
    return out


def to_review(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Serious news he has not marked as read: no buy alert until then."""
    return [n for n in items if n["level"] == "serious" and not n.get("reviewed")]
