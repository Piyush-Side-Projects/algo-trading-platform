"""Deterministic fake market data (geometric random walk). No network calls.

Intraday bars follow the NSE cash session: weekdays, 9:15 to 15:30 IST (holidays ignored), with
more volume and movement near the open and close. Daily bars are a separate walk, one per calendar day.
"""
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
IST = timezone(timedelta(hours=5, minutes=30))
SESSION_OPEN, SESSION_MINUTES = (9, 15), 375  # 9:15 to 15:30 IST


def session_times(step: timedelta, end: datetime, count: int) -> list[datetime]:
    """The last `count` intraday bar start times (UTC) on NSE weekdays before `end`'s IST date."""
    per_day = [k * step for k in range(int(timedelta(minutes=SESSION_MINUTES) / step + 0.999))]
    day = end.astimezone(IST).date() - timedelta(days=1)
    out: list[datetime] = []
    while len(out) < count:
        if day.weekday() < 5:
            start = datetime(day.year, day.month, day.day, *SESSION_OPEN, tzinfo=IST)
            out[:0] = [(start + off).astimezone(timezone.utc) for off in per_day]
        day -= timedelta(days=1)
    return out[-count:]


def _intraday_shape(ts: datetime) -> float:
    """1 at midday, higher in the first and last half hour (U-shaped activity)."""
    t = ts.astimezone(IST)
    since_open = (t.hour * 60 + t.minute) - (SESSION_OPEN[0] * 60 + SESSION_OPEN[1])
    return 1 + 1.5 * math.exp(-since_open / 30) + 0.8 * math.exp(-(SESSION_MINUTES - since_open) / 30)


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
    intraday = step < timedelta(days=1)
    times = session_times(step, end, MAX_BARS) if intraday else [end - step * (MAX_BARS - 1 - i) for i in range(MAX_BARS)]
    candles: list[Candle] = []
    for ts in times:
        shape = _intraday_shape(ts) if intraday else 1.0
        v = vol * (0.7 + 0.3 * shape)
        o = math.exp(log_p)
        log_p += revert * (log_base - log_p) + v * rng.gauss(0, 1)
        c = math.exp(log_p)
        h = max(o, c) * (1 + abs(rng.gauss(0, v / 2)))
        l = min(o, c) * (1 - abs(rng.gauss(0, v / 2)))
        candles.append(Candle(ts=ts, open=round(o, 2), high=round(h, 2), low=round(l, 2),
                              close=round(c, 2), volume=int(rng.uniform(1e5, 5e6) * shape)))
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
