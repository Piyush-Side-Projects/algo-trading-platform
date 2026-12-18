# Importing the modules registers the strategies. Add new strategy modules here.
from app.strategies import sma_crossover  # noqa: F401  (first = default in the UI)
from app.strategies import rsi_reversion  # noqa: F401
from app.strategies.base import REGISTRY, ParamSpec, Strategy, get_strategy, register

__all__ = ["REGISTRY", "ParamSpec", "Strategy", "get_strategy", "register"]
