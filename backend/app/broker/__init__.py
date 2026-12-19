from app.broker.base import AccountStatus, BrokerAccount, BrokerNotConnected
from app.broker.kite import KiteAccount


def get_account(name: str) -> BrokerAccount:
    """The read-only broker account. Kite is the only one; it reports "not connected" until it is wired."""
    if name == "kite":
        return KiteAccount()
    raise ValueError(f"Unknown broker {name!r}: only 'kite' is supported")


__all__ = ["AccountStatus", "BrokerAccount", "BrokerNotConnected", "KiteAccount", "get_account"]
