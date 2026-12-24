"""Central settings. Override any value with an environment variable (prefix ALGO_)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ALGO_", env_file=".env", extra="ignore")

    app_name: str = "Sutra"
    # Market data: only "simulated" exists until the NSE data loader is wired.
    data_provider: str = "simulated"
    # Read-only broker account. Trades are made by hand on Kite; the app never places orders.
    broker: str = "kite"
    # The account size is not a setting: it is read from Kite (app/broker/base.py, account_value).
    # Largest single position as % of equity, enforced by the risk gate. 50 by default; set
    # ALGO_MAX_POSITION_PCT=25 for NSE delivery to limit overnight gap risk. Also editable at runtime (PUT /api/risk).
    max_position_pct: float = 50.0
    # The setup live calls follow: a rule set of the Test tab, buy.sell.market (app/backtest/rules.py). Only the way to sell can
    # be swapped: weak50, alone50 (hold while the Nifty 50 is weak) or avg50. A trade keeps the way to sell it was bought with.
    live_rule: str = "lead.weak50.nifty50"
    currency: str = "INR"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    watchlist: list[str] = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN"]
    # Evening scan universe (app/scan/universe.py): Nifty 200 by default, or a comma-separated symbol list here.
    universe: str = ""
    universe_index: str = "nifty200"  # nifty200 | nifty500: the NSE index whose members the evening job filters
    universe_refresh_days: int = 7  # hard filters are re-applied weekly
    min_turnover_cr: float = 25.0  # 20-day average daily turnover, crore (suggested range 25-50)
    min_price: float = 100.0
    min_history_days: int = 60  # about 3 months of Daily bars, so recent IPOs are scanned too

    # Cloudflare Access check (app/cloud/auth.py). On AWS, require_auth is on and every /api request must carry a
    # valid Access login token for one of access_emails; locally it is off. All three values are comma-separated.
    ui_origin: str = "https://algo-trading-ui.pages.dev"  # links in alerts / Telegram point here
    require_auth: bool = False
    access_team_domain: str = ""  # e.g. piyush-trading.cloudflareaccess.com
    access_aud: str = ""  # the Access application's audience tag(s)
    access_emails: str = ""


settings = Settings()
