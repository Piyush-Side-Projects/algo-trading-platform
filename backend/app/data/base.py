"""Market data interface. Add a real feed (Kite, Upstox, CSV, ...) by implementing this."""
from abc import ABC, abstractmethod

from app.core.models import Candle, Quote


class MarketDataProvider(ABC):
    @abstractmethod
    def history(self, symbol: str, interval: str = "1d", bars: int = 250) -> list[Candle]:
        """Return the most recent `bars` candles, oldest first."""

    @abstractmethod
    def quote(self, symbol: str) -> Quote:
        """Return the latest price for a symbol."""
