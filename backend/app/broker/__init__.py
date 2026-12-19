from app.broker.base import Broker
from app.broker.demo import DemoBroker
from app.data.base import MarketDataProvider
from app.risk.gate import RiskGate


def get_broker(name: str, data: MarketDataProvider, starting_cash: float) -> RiskGate:
    """Every broker is wrapped in the RiskGate, so the risk rules apply whichever broker is behind it."""
    if name in ("demo", "paper"):
        return RiskGate(DemoBroker(data, starting_cash), data)
    if name == "kite":
        raise NotImplementedError("The Kite adapter is not wired yet: implement Broker in app/broker/kite.py and "
                                  "return RiskGate(KiteBroker(...), data) here. The risk gate stays the same.")
    raise ValueError(f"Unknown broker {name!r}. Only 'demo' (in-memory) is available; live orders are not wired yet.")


__all__ = ["Broker", "DemoBroker", "RiskGate", "get_broker"]
