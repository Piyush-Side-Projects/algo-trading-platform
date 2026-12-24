"""Today's candle for the open chart, before NSE publishes the day's file (about 6 PM).

Only the chart reads this. Calls, the scanner and the sell rule keep reading stored closes, so a price that is still moving
never makes or ends a call. Built from Upstox's 15-minute bars of the day; once the day's stored bar is final it is used
instead, because NSE's official close is not the last trade."""
from __future__ import annotations

import time as clock
from datetime import datetime, time, timedelta

from app.analysis.mtf import resample
from app.analysis.resample import weekly
from app.core.models import Candle
from app.data import upstox
from app.data.base import MarketDataProvider
from app.data.nse_eod import day_start
from app.market_calendar import CLOSE, IST, OPEN, is_trading_day

INTERVALS = ("1w", "1d", "4h")
CACHE_S = 45
_bars: dict[str, tuple[float, list[Candle]]] = {}


def _today_bars(isin: str) -> list[Candle]:
    at, bars = _bars.get(isin, (0.0, []))
    if not at or clock.monotonic() - at > CACHE_S:
        bars = upstox.fetch_today(upstox.stock_key(isin), "15m", timeout=10)
        _bars[isin] = (clock.monotonic(), bars)
    return bars


def _merge(bars: list[Candle], ts: datetime) -> Candle:
    return Candle(ts=ts, open=bars[0].open, high=max(b.high for b in bars), low=min(b.low for b in bars), close=bars[-1].close,
                  volume=sum(b.volume for b in bars))


def live_candles(data: MarketDataProvider, symbol: str, isin: str | None, interval: str, now: datetime) -> list[Candle]:
    """The candles of `interval` that hold today's trading: one on 1D and 1W, up to two on 4H. Empty before the open, on a day
    without trading and for a stock without an ISIN. Raises UpstoxError."""
    now = now.astimezone(IST)
    today = now.date()
    if not isin or not is_trading_day(today) or now.time() < OPEN:
        return []
    is_today = lambda c: c.ts.astimezone(IST).date() == today

    def stored(tf: str, n: int) -> list[Candle]:
        try:
            return data.history(symbol, tf, n)
        except ValueError:  # nothing stored yet
            return []

    final = now.time() >= CLOSE  # before that, a stored bar of today is itself unfinished
    if interval == "4h":
        bars = [c for c in stored("1h", 10) if is_today(c)] if final else []
        if not bars or bars[-1].ts.astimezone(IST).time() < time(15, 15):
            bars = [c for c in _today_bars(isin) if is_today(c)]
        return resample(bars, "4h").candles
    daily = stored("1d", 10)
    day = next((c for c in daily if is_today(c)), None) if final else None
    if day is None:
        bars = [c for c in _today_bars(isin) if is_today(c)]
        if not bars:
            return []
        day = _merge(bars, day_start(today))
    if interval == "1d":
        return [day]
    monday = today - timedelta(days=today.weekday())
    return weekly([c for c in daily if monday <= c.ts.astimezone(IST).date() < today] + [day])
