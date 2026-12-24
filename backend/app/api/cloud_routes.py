"""What the UI reads from the cloud backend: the evening scan, the universe, calls, alerts (the bell) and data quality."""
import time
from datetime import datetime, timezone
from typing import Any
from weakref import WeakKeyDictionary

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api import deps
from app.cloud.store import Store, get_store
from app.data import MarketDataProvider, upstox
from app.data.live import INTERVALS, live_candles
from app.picks import company
from app.picks.announce import in_time, record
from app.picks.rules import LISTS, sort_out

router = APIRouter(prefix="/api")


@router.get("/scan")
def scan(list_: str | None = None, store: Store = Depends(get_store)) -> dict[str, Any]:
    """The latest evening scan on its lists (app/picks/rules.py): Opportunity (a buy for the next open), Radar (the company passes, the
    price or a check doesn't yet), Universe (the numbers pass) and "own" (held or followed, but not passing)."""
    head, rows = store.latest_scan()
    if list_ and list_ not in LISTS:
        raise HTTPException(400, f"list must be one of {LISTS}")
    rows = [r for r in sort_out(rows, company.Answers(store)) if not list_ or r.get("list") == list_]
    return {"as_of": head.get("as_of") if head else None, "summary": head, "rows": rows}


class Tick(BaseModel):
    key: str
    on: bool


@router.put("/scan/{symbol}/check")
def check(symbol: str, t: Tick, store: Store = Depends(get_store)) -> dict[str, Any]:
    """He read the filing himself: an open company check counts as passed, until a filing says otherwise. The answer is the new scan."""
    if t.key not in company.OPEN:
        raise HTTPException(400, f"key must be one of {tuple(company.OPEN)}")
    company.tick(store, symbol.strip().upper(), t.key, t.on)
    out = scan(None, store)
    if t.on and out["as_of"] and in_time(out["as_of"], datetime.now(timezone.utc)):  # a buy on this tick is a call like the others
        record(store, [r for r in out["rows"] if r["symbol"] == symbol.strip().upper()], out["as_of"])
    return out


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
_ISIN_MAP_S = 600
_isins: WeakKeyDictionary[Store, tuple[float, dict[str, str]]] = WeakKeyDictionary()


def _isin_map(store: Store) -> dict[str, str]:
    """Symbol -> ISIN of the index stocks in one read, so a refresh of the whole Universe isn't 400 reads. Others are looked up
    one by one (`isin_for`) and remembered here."""
    at, known = _isins.get(store, (0.0, {}))
    if not at or time.monotonic() - at > _ISIN_MAP_S:
        known = {c["symbol"]: c["isin"] for c in (store.universe() or {}).get("candidates", []) if c.get("isin")}
        _isins[store] = (time.monotonic(), known)
    return known


def _isin(store: Store, symbol: str) -> str | None:
    known = _isin_map(store)
    if symbol not in known and (isin := store.isin_for(symbol)):
        known[symbol] = isin
    return known.get(symbol)


@router.get("/quotes")
def quotes(symbols: str, store: Store = Depends(get_store)) -> dict[str, Any]:
    """Live last prices from Upstox for up to 700 symbols (comma-separated: the whole Universe), for the screen's price
    refresh. Cached 10 seconds, so several open tabs don't multiply Upstox calls."""
    syms = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))[:700]
    now = time.monotonic()
    out: dict[str, dict] = {s: _quotes[s][1] for s in syms if s in _quotes and now - _quotes[s][0] < _QUOTE_CACHE_S}
    keys = {upstox.stock_key(isin): s for s in syms if s not in out and (isin := _isin(store, s))}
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


@router.get("/live/{symbol}")
def live(symbol: str, interval: str = "1d", store: Store = Depends(get_store), d: MarketDataProvider = Depends(deps.data_provider)) -> dict[str, Any]:
    """Today's candle for the open chart, on its timeframe (app/data/live.py)."""
    if interval not in INTERVALS:
        raise HTTPException(400, f"interval must be one of {INTERVALS}")
    sym = symbol.strip().upper()
    try:
        candles = live_candles(d, sym, _isin(store, sym), interval, datetime.now(timezone.utc))
    except upstox.UpstoxError as e:
        raise HTTPException(503, f"Live prices unavailable: {e}")
    return {"symbol": sym, "interval": interval, "candles": candles}
