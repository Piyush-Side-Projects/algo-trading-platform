"""Wires concrete implementations together once, based on settings."""
from functools import lru_cache

from app.analysis.pipeline import AnalysisRequest, AnalysisResult
from app.broker import BrokerAccount, get_account
from app.calls.desk import TradeDesk
from app.config import settings
from app.data import MarketDataProvider, get_provider
from app.risk.gate import RiskGate
from app.risk.rules import RiskParams


@lru_cache
def data_provider() -> MarketDataProvider:
    return get_provider(settings.data_provider)


@lru_cache
def account() -> BrokerAccount:
    return get_account(settings.broker)


@lru_cache
def gate() -> RiskGate:
    return RiskGate(data_provider(), RiskParams(max_position_pct=settings.max_position_pct), capital=settings.capital)


def chart(symbol: str, interval: str = "1d") -> AnalysisResult:
    """The symbol's analysis with default settings: what the scanner and the calls read."""
    from app.api.routes import analysis
    return analysis(AnalysisRequest(symbol=symbol, interval=interval), data_provider())


@lru_cache
def desk() -> TradeDesk:
    """Trades, plans, feelings and gate settings are saved in the state store (DynamoDB on AWS) and replayed here."""
    from app.cloud.store import get_store
    return TradeDesk(account(), gate(), chart, get_store())


def fresh_gate() -> RiskGate:
    """The gate with every saved trade applied, including ones another process booked."""
    d = desk()
    d.refresh()
    return d.gate
