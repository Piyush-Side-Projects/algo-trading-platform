"""The Dashboard tab: breadth, volatility and index moves, worked out each evening (app/market/overview.py)."""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.backtest.store import BundleStore, get_bundle_store
from app.market.overview import BUNDLE

router = APIRouter(prefix="/api")
Line = list[float | None]


class Breadth(BaseModel):
    above50: Line  # % of the stocks above their average
    above200: Line
    up: list[int]
    down: list[int]
    highs: list[int | None]  # closes at a 1-year high
    lows: list[int | None]


class IndexLine(BaseModel):
    key: str
    label: str
    group: Literal["main", "sector"]
    closes: Line


class MarketState(BaseModel):
    kind: Literal["strong", "choppy", "weak"]
    nifty_above_50: bool
    above200: float


class Overview(BaseModel):
    """Every list has one value per day of `days`. Empty until the first evening run."""
    as_of: str | None = None
    stocks: int = 0
    days: list[str] = []
    breadth: Breadth | None = None
    vix: Line = []
    indexes: list[IndexLine] = []
    state: MarketState | None = None


@router.get("/market", response_model=Overview)
def market(bundles: BundleStore = Depends(get_bundle_store)):
    return bundles.load(BUNDLE) or Overview()
