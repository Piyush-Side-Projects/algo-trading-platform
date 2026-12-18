from app.core.models import Candle, Side, Signal
from app.strategies.base import ParamSpec, Strategy, register
from app.strategies.indicators import rsi


@register
class RsiReversion(Strategy):
    name = "rsi_reversion"
    description = "Buy when RSI drops below the oversold level, sell when it rises above overbought."
    params = [
        ParamSpec(name="period", type="int", default=14, min=2, max=50, description="RSI period"),
        ParamSpec(name="oversold", type="float", default=30, min=5, max=50, description="Buy below"),
        ParamSpec(name="overbought", type="float", default=70, min=50, max=95, description="Sell above"),
    ]

    def generate_signals(self, symbol: str, candles: list[Candle]) -> list[Signal]:
        closes = [c.close for c in candles]
        values = rsi(closes, int(self.p["period"]))
        signals: list[Signal] = []
        for i in range(1, len(candles)):
            prev, cur = values[i - 1], values[i]
            if prev is None or cur is None:
                continue
            if prev >= self.p["oversold"] > cur:
                signals.append(Signal(ts=candles[i].ts, symbol=symbol, side=Side.BUY,
                                      price=closes[i], reason=f"RSI {cur:.1f} < {self.p['oversold']}"))
            elif prev <= self.p["overbought"] < cur:
                signals.append(Signal(ts=candles[i].ts, symbol=symbol, side=Side.SELL,
                                      price=closes[i], reason=f"RSI {cur:.1f} > {self.p['overbought']}"))
        return signals
