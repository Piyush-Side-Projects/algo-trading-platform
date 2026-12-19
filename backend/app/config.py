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
    # Evening scan universe (app/scan/universe.py): Nifty 200 by default, or a comma-separated symbol list here.
    universe: str = ""
    universe_refresh_days: int = 7  # hard filters are re-applied weekly
    min_turnover_cr: float = 25.0  # 20-day average daily turnover, crore (suggested range 25-50)
    min_price: float = 100.0
    min_history_days: int = 200

    # Cloudflare Access check (app/cloud/auth.py). On AWS, require_auth is on and every /api request must carry a
    # valid Access login token for one of access_emails; locally it is off. All three values are comma-separated.
    ui_origin: str = "https://algo-trading-ui.pages.dev"  # links in alerts / Telegram point here
    require_auth: bool = False
    access_team_domain: str = ""  # e.g. piyush-trading.cloudflareaccess.com
    access_aud: str = ""  # the Access application's audience tag(s)
    access_emails: str = ""


settings = Settings()
