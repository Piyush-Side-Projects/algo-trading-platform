"""The Multibagger list in the left rail and its panel (app/growth)."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.cloud.store import Store, get_store
from app.growth import book, hold

router = APIRouter(prefix="/api/multibagger")
NEWS_SHOWN = 8
KEYS = {k for k, _, _ in book.HAND_CHECKS}


def _row(r: dict, figures: dict, prices: dict, filings: dict, filed: dict) -> dict[str, Any]:
    sym, f = r["symbol"], figures.get(r["symbol"]) or {}
    mine = filings.get(sym, [])
    review = book.to_review(mine)
    shown = review + [n for n in mine if n not in review]
    return {**{k: r.get(k) for k in ("symbol", "name", "stage", "note", "by")}, "hand": r.get("hand") or [], "checked": book.checked(r, filed.get(sym)), "filed": (filed.get(sym) or {}).get("checks") or {}, "figures": f or None, "price": prices.get(sym),
            "news": sorted(shown[:max(NEWS_SHOWN, len(review))], key=lambda n: n["at"], reverse=True), "review": len(review), "full_pct": hold.full_pct(f.get("market_cap"))}


@router.get("")
def multibagger(store: Store = Depends(get_store)) -> dict[str, Any]:
    rows, figures, prices, filings = book.listed(store), book.by_symbol(store, book.FIGURES), book.by_symbol(store, book.PRICE), book.news(store)
    filed = book.by_symbol(store, book.FILED)
    as_of = (store.get("SCAN#LATEST", "STATE") or {}).get("as_of")
    for p in prices.values():  # a breakout is for the next open only: one from an evening whose scan has been replaced is over
        p["ready"] = p["ready"] and as_of in (None, p["day"])
    # a filing about a held stock that isn't on the list still has to be readable
    others = {sym: items[:NEWS_SHOWN] for sym, items in filings.items() if sym not in {r["symbol"] for r in rows}}
    return {
        "rows": [_row(r, figures, prices, filings, filed) for r in rows], "others": others,
        "hand_checks": [{"key": k, "text": t, "where": w} for k, t, w in book.HAND_CHECKS],
        "sell": [f"Two weekly closes in a row under its {hold.WEEKS}-week average.", f"Stop-loss {hold.STOP_PCT}% under your buy.",
                 "News that breaks your trust in the accounts or the people. You decide after reading the filing."],
    }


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
    book.change(store, symbol, stage=stage, hand=hand, dropped_by="you" if stage == "dropped" else None)
    return multibagger(store)


@router.post("/{symbol}/reviewed")
def reviewed(symbol: str, store: Store = Depends(get_store)) -> dict[str, Any]:
    """He has read every filing marked for review."""
    for n in book.to_review(book.news(store).get(symbol, [])):
        store.update_if(book.NEWS, n["id"], "reviewed", None, True)
    return multibagger(store)
