"""Higher-timeframe candles for the alignment flag.

Uses the data provider's own interval when it has one and builds weekly candles
from daily ones. 4H is deliberately not mapped yet: how to cut NSE's
9:15-15:30 session into 4H candles is still an open decision.
"""
from datetime import datetime, timedelta, timezone

from app.core.models import Candle
from app.data import MarketDataProvider

# chart interval -> next timeframe up used for alignment
HTF_FOR = {"1m": "15m", "5m": "1h", "15m": "1h", "1h": "1d", "1d": "1w"}
STEP = {"1m": timedelta(minutes=1), "5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1), "1d": timedelta(days=1), "1w": timedelta(weeks=1)}
IST = timezone(timedelta(hours=5, minutes=30))
HTF_LOOKBACK_BARS = 300  # HTF candles before the chart starts, so its structure is already formed


def weekly(daily: list[Candle]) -> list[Candle]:
    """Group daily candles into Monday-start weeks (IST dates)."""
    out: list[Candle] = []
    key, days = None, []

    def close_week() -> None:
        if days:
            start = datetime(key.year, key.month, key.day, tzinfo=IST).astimezone(timezone.utc)
            out.append(Candle(ts=start, open=days[0].open, high=max(c.high for c in days), low=min(c.low for c in days),
                              close=days[-1].close, volume=sum(c.volume for c in days)))

    for c in daily:
        d = c.ts.astimezone(IST).date()
        monday = d - timedelta(days=d.weekday())
        if monday != key:
            close_week()
            key, days = monday, []
        days.append(c)
    close_week()
    return out


def htf_candles(d: MarketDataProvider, symbol: str, interval: str, chart_start: datetime) -> tuple[list[Candle], timedelta]:
    if interval not in STEP:
        raise ValueError(f"Unsupported higher timeframe {interval!r}; use one of {list(STEP)}")
    if interval == "1w":
        return weekly(d.history(symbol, "1d", 5000)), STEP["1w"]
    bars = d.history(symbol, interval, 5000)
    # keep a fixed amount of history before the chart, plus everything after it
    first = next((i for i, c in enumerate(bars) if c.ts >= chart_start), len(bars))
    return bars[max(0, first - HTF_LOOKBACK_BARS):], STEP[interval]
