from app.broker.base import Broker
from app.broker.paper import PaperBroker
from app.data.base import MarketDataProvider


def get_broker(name: str, data: MarketDataProvider, starting_cash: float) -> Broker:
    if name == "paper":
        return PaperBroker(data, starting_cash)
    raise ValueError(f"Unknown broker {name!r}. Only 'paper' is available; live trading is not implemented.")
