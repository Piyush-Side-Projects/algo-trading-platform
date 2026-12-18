"""Strategy interface + registry.

To add a strategy: subclass Strategy, set `name`, `description`, `params`,
implement `generate_signals`, and decorate the class with @register.
It then appears automatically in the API and the UI.
"""
from abc import ABC, abstractmethod
from typing import Any, ClassVar

from pydantic import BaseModel

from app.core.models import Candle, Signal


class ParamSpec(BaseModel):
    name: str
    type: str  # "int" | "float"
    default: float
    min: float | None = None
    max: float | None = None
    description: str = ""


class Strategy(ABC):
    name: ClassVar[str]
    description: ClassVar[str] = ""
    params: ClassVar[list[ParamSpec]] = []

    def __init__(self, **overrides: Any) -> None:
        self.p: dict[str, float] = {}
        for spec in self.params:
            value = overrides.get(spec.name, spec.default)
            self.p[spec.name] = int(value) if spec.type == "int" else float(value)

    @abstractmethod
    def generate_signals(self, symbol: str, candles: list[Candle]) -> list[Signal]:
        """Return BUY/SELL signals for the given candle history (oldest first)."""


REGISTRY: dict[str, type[Strategy]] = {}


def register(cls: type[Strategy]) -> type[Strategy]:
    REGISTRY[cls.name] = cls
    return cls


def get_strategy(name: str, **params: Any) -> Strategy:
    if name not in REGISTRY:
        raise ValueError(f"Unknown strategy {name!r}. Available: {list(REGISTRY)}")
    return REGISTRY[name](**params)
