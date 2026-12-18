"""Deterministic fake market data (geometric random walk). No network calls."""
import hashlib
import math
import random
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from app.core.models import Candle, Quote
from app.data.base import MarketDataProvider

_INTERVALS = {"1m": timedelta(minutes=1), "5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
              "1h": timedelta(hours=1), "1d": timedelta(days=1)}


MAX_BARS = 5000


def _seed(symbol: str, interval: str) -> int:
    return int(hashlib.sha256(f"{symbol}:{interval}".encode()).hexdigest()[:8], 16)


@lru_cache(maxsize=256)
def _series(symbol: str, interval: str, end: datetime) -> tuple[Candle, ...]:
    """One fixed walk per (symbol, interval), so every request slices the same prices."""
    rng = random.Random(_seed(symbol, interval))
    step = _INTERVALS[interval]
    base = 100 + random.Random(_seed(symbol, "base")).random() * 2900  # same anchor for every interval
    # Daily vol 1.2-2.4%, scaled down for intraday bars (6.25h trading day).
    vol = (0.012 + rng.random() * 0.012) * math.sqrt(min(1.0, step / timedelta(hours=6.25)))
    revert = 0.01  # mean reversion keeps long series in a sensible price range
    log_base, log_p = math.log(base), math.log(base)
    candles: list[Candle] = []
    for i in range(MAX_BARS):
        ts = end - step * (MAX_BARS - 1 - i)
        o = math.exp(log_p)
        log_p += revert * (log_base - log_p) + vol * rng.gauss(0, 1)
        c = math.exp(log_p)
        h = max(o, c) * (1 + abs(rng.gauss(0, vol / 2)))
        l = min(o, c) * (1 - abs(rng.gauss(0, vol / 2)))
        candles.append(Candle(ts=ts, open=round(o, 2), high=round(h, 2), low=round(l, 2),
                              close=round(c, 2), volume=int(rng.uniform(1e5, 5e6))))
    return tuple(candles)


class SimulatedDataProvider(MarketDataProvider):
    def history(self, symbol: str, interval: str = "1d", bars: int = 250) -> list[Candle]:
        if interval not in _INTERVALS:
            raise ValueError(f"Unsupported interval {interval!r}; use one of {list(_INTERVALS)}")
        # Anchor to the current day so the series (and paper fills) stay stable within a day.
        end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        return list(_series(symbol, interval, end)[-min(bars, MAX_BARS):])

    def quote(self, symbol: str) -> Quote:
        prev, last = self.history(symbol, "1d", 2)
        change = last.close - prev.close
        return Quote(symbol=symbol, ltp=last.close, change=round(change, 2),
                     change_pct=round(change / prev.close * 100, 2), ts=last.ts)
