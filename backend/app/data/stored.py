"""Market data read from the cloud stores: Parquet candles on S3 saved by the evening job (NSE daily, Yahoo 1h),
looked up by ISIN through the state table so a renamed stock keeps its history.

A stock outside the scanned universe (an open position in a small cap, say) has nothing stored, and nothing keeps it
up to date. With fetch_missing (the app's default) its bars are loaded from Yahoo the first time it is opened, saved
like the universe's, and topped up when they are more than a few days old, so it gets the same chart and calls.
The evening job turns this off: it loads its own bars first and must not double the Yahoo calls."""
import logging
from datetime import datetime, timedelta, timezone

from app.cloud.candles import CandleStore, get_candle_store, merge_candles
from app.cloud.store import Store, get_store
from app.core.models import Candle, Quote
from app.data import yahoo
from app.data.base import MarketDataProvider

log = logging.getLogger(__name__)
INTERVALS = ("1d", "1h")
STALE_AFTER = timedelta(days=4)  # a long weekend plus a holiday; older than this, top it up
TOP_UP = {"1d": "1mo", "1h": "60d"}


class StoredDataProvider(MarketDataProvider):
    def __init__(self, store: Store | None = None, candles: CandleStore | None = None, fetch_missing: bool = True) -> None:
        self._store, self._candles, self.fetch_missing = store, candles, fetch_missing

    @property
    def store(self) -> Store:
        return self._store or get_store()

    @property
    def candles(self) -> CandleStore:
        return self._candles or get_candle_store()

    def key(self, symbol: str) -> str:
        return self.store.isin_for(symbol.upper()) or symbol.upper()

    def history(self, symbol: str, interval: str = "1d", bars: int = 250, fill: bool = True) -> list[Candle]:
        if interval not in INTERVALS:
            raise ValueError(f"Stored data has {list(INTERVALS)} bars only (4H and weekly are built from them)")
        key = self.key(symbol)
        candles = self.candles.load(key, interval)
        if self.fetch_missing and fill:
            candles = self._fill(symbol, key, interval, candles)
        if not candles:
            raise ValueError(f"No {interval} data stored for {symbol} yet: it is filled by the evening job")
        return candles[-bars:]

    def quote(self, symbol: str) -> Quote:
        bars = self.history(symbol, "1d", 2, fill=False)  # quotes read what is stored; only a chart loads more
        last = bars[-1]
        prev = bars[-2] if len(bars) > 1 else last
        change = last.close - prev.close
        return Quote(symbol=symbol.upper(), ltp=last.close, change=round(change, 2),
                     change_pct=round(change / prev.close * 100, 2) if prev.close else 0.0, ts=last.ts)

    def _fill(self, symbol: str, key: str, interval: str, candles: list[Candle]) -> list[Candle]:
        """Load a stock that was never stored, or top up one whose last bar is stale. Never raises: on a Yahoo
        failure the stored bars (possibly none) are returned as they are."""
        if candles and datetime.now(timezone.utc) - candles[-1].ts.astimezone(timezone.utc) < STALE_AFTER:
            return candles
        try:
            fresh = yahoo.fetch(symbol.upper(), interval, TOP_UP[interval] if candles else None)
        except (yahoo.YahooError, ValueError) as e:
            log.warning("on-demand %s %s from Yahoo failed: %s", symbol, interval, e)
            return candles
        if not fresh:
            return candles
        try:
            return self.candles.save(key, interval, fresh)
        except Exception as e:  # can't save (permissions, S3 down): still show the bars
            log.warning("could not save on-demand %s %s: %s", symbol, interval, e)
            return merge_candles(candles, fresh)
