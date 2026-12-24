"""Market data read from the cloud stores: Parquet candles on S3 saved by the evening job (NSE daily, Upstox 1h),
looked up by ISIN through the state table so a renamed stock keeps its history.

A stock outside the scanned universe (an open position in a small cap, a Multibagger) has nothing stored. When the app asks
for it, its candles come straight from Upstox and are kept for a few minutes. It is also added to the store's EXTRA list: the
evening job then stores its daily history and keeps it up to date (its 1h bars always come from Upstox)."""
import logging
import time

from app.cloud.candles import CandleStore, get_candle_store
from app.cloud.store import Store, get_store
from app.core.models import Candle, Quote
from app.data import upstox
from app.data.base import MarketDataProvider

log = logging.getLogger(__name__)
KEEP_S, KEEP_FAILED_S, KEEP_STOCKS = 300, 60, 24  # seconds the candles, or a failure, are kept; and for how many stocks

INTERVALS = ("1d", "1h")


class StoredDataProvider(MarketDataProvider):
    def __init__(self, store: Store | None = None, candles: CandleStore | None = None, remember_missing: bool = True, fetch=upstox.fetch) -> None:
        self._store, self._candles, self.remember_missing, self._fetch = store, candles, remember_missing, fetch
        self._live: dict[tuple[str, str], tuple[float, list[Candle]]] = {}

    @property
    def store(self) -> Store:
        return self._store or get_store()

    @property
    def candles(self) -> CandleStore:
        return self._candles or get_candle_store()

    def key(self, symbol: str) -> str:
        return self.store.isin_for(symbol.upper()) or symbol.upper()

    def _from_upstox(self, symbol: str, interval: str) -> list[Candle]:
        """The candles of a stock nothing is stored for. Empty when its ISIN isn't known or Upstox doesn't answer."""
        isin = self.store.isin_for(symbol.upper())
        if not isin:
            return []
        until, bars = self._live.get((isin, interval), (0.0, []))
        if time.monotonic() < until:
            return bars
        try:
            bars = self._fetch(upstox.stock_key(isin), interval)
        except upstox.UpstoxError as e:
            log.warning("%s candles of %s: %s", interval, symbol, e)
            bars = []
        while len(self._live) >= KEEP_STOCKS:
            self._live.pop(next(iter(self._live)))
        self._live[(isin, interval)] = (time.monotonic() + (KEEP_S if bars else KEEP_FAILED_S), bars)
        return bars

    def history(self, symbol: str, interval: str = "1d", bars: int = 250) -> list[Candle]:
        if interval not in INTERVALS:
            raise ValueError(f"Stored data has {list(INTERVALS)} bars only (4H and weekly are built from them)")
        candles = self.candles.load(self.key(symbol), interval)
        if not candles:
            if interval == "1d" and self.remember_missing:
                try:
                    self.store.add_extra(symbol)
                except Exception:  # remembering is best effort; the message below still stands
                    pass
            if self.remember_missing and (live := self._from_upstox(symbol, interval)):
                return live[-bars:]
            if interval == "1d" and self.remember_missing:
                raise ValueError(f"{symbol.upper()} isn't in the scanned universe, so its history isn't stored yet. "
                                 "It loads in tonight's evening run, and from then on it updates every evening.")
            raise ValueError(f"No {interval} data stored for {symbol} yet: it is filled by the evening job")
        return candles[-bars:]

    def quote(self, symbol: str) -> Quote:
        bars = self.history(symbol, "1d", 2)
        last = bars[-1]
        prev = bars[-2] if len(bars) > 1 else last
        change = last.close - prev.close
        return Quote(symbol=symbol.upper(), ltp=last.close, change=round(change, 2),
                     change_pct=round(change / prev.close * 100, 2) if prev.close else 0.0, ts=last.ts)
