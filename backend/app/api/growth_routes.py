"""The Multibagger list in the left rail and its panel (app/growth)."""
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.cloud.store import Store, get_store
from app.data import nse_eod
from app.growth import book, hold, news
from app.growth.screen import next_season

router = APIRouter(prefix="/api/multibagger")
IST = timezone(timedelta(hours=5, minutes=30))
NEWS_SHOWN = 8
KEYS = {k for k, _, _ in book.HAND_CHECKS}


def _row(r: dict, figures: dict, prices: dict, filings: dict) -> dict[str, Any]:
    sym, f = r["symbol"], figures.get(r["symbol"]) or {}
    mine = filings.get(sym, [])
    review = book.to_review(mine)
    shown = review + [n for n in mine if n not in review]
    return {**{k: r.get(k) for k in ("symbol", "name", "stage", "note", "by")}, "hand": r.get("hand") or [], "figures": f or None, "price": prices.get(sym),
            "news": sorted(shown[:max(NEWS_SHOWN, len(review))], key=lambda n: n["at"], reverse=True), "review": len(review), "full_pct": hold.full_pct(f.get("market_cap"))}


@router.get("")
def multibagger(store: Store = Depends(get_store)) -> dict[str, Any]:
    rows, figures, prices, filings = book.listed(store), book.by_symbol(store, book.FIGURES), book.by_symbol(store, book.PRICE), book.news(store)
    as_of = (store.get("SCAN#LATEST", "STATE") or {}).get("as_of")
    for p in prices.values():  # a breakout is for the next open only: one from an evening whose scan has been replaced is over
        p["ready"] = p["ready"] and as_of in (None, p["day"])
    s, n = book.state(store, "SCREEN"), book.state(store, "NEWS")
    # a filing about a held stock that isn't on the list still has to be readable
    others = {sym: items[:NEWS_SHOWN] for sym, items in filings.items() if sym not in {r["symbol"] for r in rows}}
    return {
        "rows": [_row(r, figures, prices, filings) for r in rows], "others": others,
        "hand_checks": [{"key": k, "text": t, "where": w} for k, t, w in book.HAND_CHECKS],
        "sell": [f"Two weekly closes in a row under its {hold.WEEKS}-week average.", f"Stop-loss {hold.STOP_PCT}% under your buy.",
                 "News that breaks your trust in the accounts or the people. You decide after reading the filing."],
        "screen": {**{k: s.get(k) for k in ("season", "finished", "total", "found", "unread", "note")}, "left": len(s.get("queue") or []),
                   "next": next_season(datetime.now(IST).date()).isoformat()},
        "news_checked": n.get("checked"), "news_problem": bool(n) and (n.get("feeds") or {}).get("announcements") != "ok",
    }


class Add(BaseModel):
    symbol: str = Field(pattern=r"^\s*[A-Za-z0-9&-]{1,20}\s*$")


@router.post("")
def add(a: Add, store: Store = Depends(get_store)) -> dict[str, Any]:
    sym = a.symbol.strip().upper()
    row = book.get(store, sym)
    if row and row["stage"] != "dropped":
        raise HTTPException(409, f"{sym} is on the list already.")
    if row:
        book.change(store, sym, stage="found", dropped_by=None)
        return multibagger(store)
    try:
        c = news.companies().get(sym)
    except nse_eod.NseError:
        raise HTTPException(503, "NSE's company list can't be reached right now. Try again in a few minutes.")
    if c is None:
        raise HTTPException(404, f"{sym} is not on NSE's main board. Use the NSE symbol; SME stocks can't be followed.")
    if c["series"] != "EQ":
        raise HTTPException(422, f"{sym} trades in series {c['series']}, under trade restrictions. The app follows normal (EQ) stocks only.")
    store.save_instrument(c["isin"], symbol=sym, name=c["name"])
    book.add(store, sym, by="you", name=c["name"])
    return multibagger(store)


class Change(BaseModel):
    stage: book.Stage | None = None
    hand: list[str] | None = None


@router.put("/{symbol}")
def change(symbol: str, c: Change, store: Store = Depends(get_store)) -> dict[str, Any]:
    row = book.get(store, symbol)
    if row is None:
        raise HTTPException(404, f"{symbol} is not on the list.")
    hand = sorted(KEYS & set(c.hand)) if c.hand is not None else row.get("hand") or []
    stage = c.stage or row["stage"]
    if stage == "watching" and set(hand) != KEYS:
        raise HTTPException(422, "Tick all five checks first.")
    book.change(store, symbol, stage=stage, hand=hand, dropped_by="you" if stage == "dropped" else None)
    return multibagger(store)


@router.post("/{symbol}/reviewed")
def reviewed(symbol: str, store: Store = Depends(get_store)) -> dict[str, Any]:
    """He has read every filing marked for review."""
    for n in book.to_review(book.news(store).get(symbol, [])):
        store.update_if(book.NEWS, n["id"], "reviewed", None, True)
    return multibagger(store)
