"""What the UI reads from the cloud backend: the evening scan, the universe, calls, alerts (the bell) and data quality."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.cloud.store import Store, get_store
from app.data import upstox
from app.scan.scanner import LISTS

router = APIRouter(prefix="/api")


@router.get("/scan")
def scan(list_: str | None = None, store: Store = Depends(get_store)) -> dict[str, Any]:
    """The latest evening scan: Opportunity (in buy zone), Radar (waiting), Basing (near a low, no setup yet) and Universe rows, best first."""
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


_QUOTE_CACHE_S = 10
_quotes: dict[str, tuple[float, dict]] = {}


@router.get("/quotes")
def quotes(symbols: str, store: Store = Depends(get_store)) -> dict[str, Any]:
    """Live last prices from Upstox for up to 100 symbols (comma-separated), for the screen's price refresh.
    Cached 10 seconds, so several open tabs don't multiply Upstox calls."""
    import time

    syms = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))[:100]
    now = time.monotonic()
    out: dict[str, dict] = {s: _quotes[s][1] for s in syms if s in _quotes and now - _quotes[s][0] < _QUOTE_CACHE_S}
    keys = {upstox.stock_key(isin): s for s in syms if s not in out and (isin := store.isin_for(s))}
    if keys:
        try:
            got = upstox.ltp(list(keys))
        except upstox.UpstoxError as e:
            raise HTTPException(503, f"Live prices unavailable: {e}")
        for key, q in got.items():
            sym = keys.get(key)
            if not sym:
                continue
            chg = round((q["ltp"] / q["prev_close"] - 1) * 100, 2) if q.get("prev_close") else None
            out[sym] = {"symbol": sym, "ltp": q["ltp"], "change_pct": chg}
            _quotes[sym] = (now, out[sym])
    return {"quotes": [out[s] for s in syms if s in out]}
