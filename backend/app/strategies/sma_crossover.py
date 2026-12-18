from app.core.models import Candle, Side, Signal
from app.strategies.base import ParamSpec, Strategy, register
from app.strategies.indicators import sma


@register
class SmaCrossover(Strategy):
    name = "sma_crossover"
    description = "Buy when the fast SMA crosses above the slow SMA, sell when it crosses below."
    params = [
        ParamSpec(name="fast", type="int", default=10, min=2, max=100, description="Fast SMA period"),
        ParamSpec(name="slow", type="int", default=30, min=5, max=300, description="Slow SMA period"),
    ]

    def generate_signals(self, symbol: str, candles: list[Candle]) -> list[Signal]:
        closes = [c.close for c in candles]
        fast, slow = sma(closes, int(self.p["fast"])), sma(closes, int(self.p["slow"]))
        signals: list[Signal] = []
        for i in range(1, len(candles)):
            if None in (fast[i], slow[i], fast[i - 1], slow[i - 1]):
                continue
            if fast[i - 1] <= slow[i - 1] and fast[i] > slow[i]:
                signals.append(Signal(ts=candles[i].ts, symbol=symbol, side=Side.BUY,
                                      price=closes[i], reason="fast SMA crossed above slow"))
            elif fast[i - 1] >= slow[i - 1] and fast[i] < slow[i]:
                signals.append(Signal(ts=candles[i].ts, symbol=symbol, side=Side.SELL,
                                      price=closes[i], reason="fast SMA crossed below slow"))
        return signals
