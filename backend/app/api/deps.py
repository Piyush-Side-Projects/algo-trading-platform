"""Wires concrete implementations together once, based on settings."""
from functools import lru_cache

from app.broker import Broker, get_broker
from app.config import settings
from app.data import MarketDataProvider, get_provider


@lru_cache
def data_provider() -> MarketDataProvider:
    return get_provider(settings.data_provider)


@lru_cache
def broker() -> Broker:
    return get_broker(settings.broker, data_provider(), settings.starting_cash)
