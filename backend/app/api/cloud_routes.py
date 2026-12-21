"""What the UI reads from the cloud backend: the evening scan, the universe, calls, alerts (the bell) and data quality."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.cloud.store import Store, get_store

router = APIRouter(prefix="/api")
LISTS = ("opportunity", "radar", "universe")


@router.get("/scan")
def scan(list_: str | None = None, store: Store = Depends(get_store)) -> dict[str, Any]:
    """The latest evening scan: Opportunity (in buy zone), Radar (waiting) and Universe rows, best first."""
    head, rows = store.latest_scan()
    if list_ and list_ not in LISTS:
        raise HTTPException(400, f"list must be one of {LISTS}")
    rows = [r for r in rows if not list_ or r.get("list") == list_]
    rows.sort(key=lambda r: (LISTS.index(r.get("list", "universe")), -(r.get("passed") or 0), r["symbol"]))
    return {"as_of": head.get("as_of") if head else None, "summary": head, "rows": rows}


@router.get("/universe")
def universe(store: Store = Depends(get_store)) -> dict[str, Any]:
    """This week's universe: members, and every excluded stock with the filters it failed."""
    u = store.universe()
    if not u:
        return {"refreshed": None, "members": [], "excluded": [], "checks": {}, "rules": {}}
    return {k: u.get(k) for k in ("refreshed", "members", "excluded", "checks", "rules")}


@router.get("/calls")
def calls(limit: int = 50, store: Store = Depends(get_store)) -> list[dict[str, Any]]:
    return store.calls(min(limit, 200))


@router.get("/alerts")
def alerts(limit: int = 50, store: Store = Depends(get_store)) -> dict[str, Any]:
    """The bell: newest alerts first, and how many are unread."""
    items = [{k: v for k, v in a.items() if k != "sk"} for a in store.alerts(min(limit, 200))]
    return {"unread": sum(1 for a in items if not a.get("read")), "items": items}


class ReadRequest(BaseModel):
    ids: list[str] | None = None  # None = mark every alert read


@router.post("/alerts/read")
def mark_read(req: ReadRequest, store: Store = Depends(get_store)) -> dict[str, int]:
    return {"marked": store.mark_alerts_read(set(req.ids) if req.ids is not None else None)}


@router.get("/data/status")
def data_status(store: Store = Depends(get_store)) -> dict[str, Any]:
    """Per-stock data-quality flags from the last scan (daily from NSE, 4H from Upstox)."""
    head, rows = store.latest_scan()
    return {"as_of": head.get("as_of") if head else None, "sources": head.get("sources") if head else None,
            "stocks": {r["symbol"]: r.get("data") for r in rows}}
