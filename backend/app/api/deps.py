"""Wires concrete implementations together once, based on settings."""
from datetime import date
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
    return RiskGate(data_provider(), RiskParams(max_position_pct=settings.max_position_pct))


def chart(symbol: str, interval: str = "1d") -> AnalysisResult:
    """The symbol's analysis with default settings: what the scanner and the calls read."""
    from app.api.routes import analysis
    return analysis(AnalysisRequest(symbol=symbol, interval=interval), data_provider())


def against(symbol: str) -> dict[str, int]:
    """Evening -> how the stock did next to the Nifty 50 and its sector, from the last evening scan (calls/breakout.py)."""
    from app.backtest.store import get_bundle_store
    from app.calls.breakout import BUNDLE
    return ((get_bundle_store().load(BUNDLE) or {}).get("against") or {}).get(symbol, {})


def growth() -> dict[str, str]:
    """Symbol -> stage of the Multibagger list (app/growth/book.py)."""
    from app.cloud.store import get_store
    from app.growth.book import followed
    return {s: r["stage"] for s, r in followed(get_store()).items()}


def half_year(symbol: str) -> float | None:
    """How much its yearly profit grew over the last 6 months, from the last evening scan (picks/profits.py)."""
    from app.backtest.store import get_bundle_store
    from app.picks.profits import BUNDLE
    numbers = ((get_bundle_store().load(BUNDLE) or {}).get("stocks") or {}).get(symbol)
    return numbers[3] if numbers else None


def split_since(symbol: str, day: date) -> float:
    from app.backtest.store import get_bundle_store
    from app.data import splits
    return splits.since(splits.load(get_bundle_store()).get(symbol, []), day)


@lru_cache
def desk() -> TradeDesk:
    """Trades, plans, feelings and gate settings are saved in the state store (DynamoDB on AWS) and replayed here."""
    from app.cloud.store import get_store
    return TradeDesk(account(), gate(), chart, get_store(), against, growth, lambda s: data_provider().history(s, "1d", 1300), half_year, split_since)


def fresh_gate() -> RiskGate:
    """The gate with every saved trade applied, including ones another process booked."""
    d = desk()
    d.refresh()
    return d.gate
