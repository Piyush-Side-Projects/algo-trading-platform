from app.data.base import MarketDataProvider
from app.data.simulated import SimulatedDataProvider

PROVIDERS: dict[str, type[MarketDataProvider]] = {"simulated": SimulatedDataProvider}


def get_provider(name: str) -> MarketDataProvider:
    if name not in PROVIDERS:
        raise ValueError(f"Unknown data provider {name!r}. Available: {list(PROVIDERS)}")
    return PROVIDERS[name]()
