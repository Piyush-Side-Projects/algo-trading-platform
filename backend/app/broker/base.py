"""Broker interface. A live broker adapter would implement this same contract.

There is deliberately NO live implementation in this repo yet.
"""
from abc import ABC, abstractmethod

from app.core.models import Funds, Order, OrderRequest, Position


class Broker(ABC):
    is_live: bool = False

    @abstractmethod
    def place_order(self, req: OrderRequest) -> Order: ...

    @abstractmethod
    def cancel_order(self, order_id: str) -> Order: ...

    @abstractmethod
    def orders(self) -> list[Order]: ...

    @abstractmethod
    def positions(self) -> list[Position]: ...

    @abstractmethod
    def funds(self) -> Funds: ...

    @abstractmethod
    def reset(self) -> None: ...
