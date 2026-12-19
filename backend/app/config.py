"""Central settings. Override any value with an environment variable (prefix ALGO_)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ALGO_", env_file=".env", extra="ignore")

    app_name: str = "Algo Trading Platform"
    # Which implementations to wire up. Only "simulated" data and the in-memory "demo" broker exist today;
    # real trades will go through a Kite adapter (broker="kite") added later behind the same interface.
    # real providers/brokers get added later as new modules behind the same interfaces.
    data_provider: str = "simulated"
    broker: str = "demo"
    starting_cash: float = 1_000_000.0
    # Largest single position as % of equity, enforced by the risk gate (video 20). 50 by default; set
    # ALGO_MAX_POSITION_PCT=25 for live NSE delivery to limit overnight gap risk. Also editable at runtime
    # (PUT /api/broker/risk or the Risk tab). Less than 1R on a very tight stop is preferred to concentration.
    max_position_pct: float = 50.0
    currency: str = "INR"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    watchlist: list[str] = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN"]


settings = Settings()
