# Algo Trading Platform

A starting point for a new stock market strategy and setup: a web UI plus a modular Python backend.

**Paper trading only.** Market data is simulated and orders are filled in memory. Nothing in this repo talks to a real broker.

## Stack

| Part | Tech |
| --- | --- |
| Backend | Python 3.11+, FastAPI, Pydantic |
| Frontend | React + TypeScript (Vite), Recharts |

## Run it

```bash
# 1. Backend  (http://127.0.0.1:8000, API docs at /docs)
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload

# 2. Frontend (http://localhost:5173), in a second terminal
cd frontend
npm install
npm run dev
```

Tests: `cd backend && pytest`

## What the UI does

- **Market**: watchlist with prices and a price chart per symbol (5m / 15m / 1h / 1d).
- **Backtest**: pick a strategy, tune its parameters, run it on a symbol, and see return, drawdown, win rate, the equity curve and every trade.
- **Paper trading**: place market/limit paper orders, see positions, funds and the order book, cancel open orders, reset the account.

## Backend layout

Each layer sits behind a small interface so it can be replaced once the real design is decided.

```
backend/app/
  config.py            settings (env vars prefixed ALGO_)
  core/models.py       shared domain models: Candle, Quote, Signal, Order, Position, Funds
  data/                MarketDataProvider interface + SimulatedDataProvider
  strategies/          Strategy interface, registry, indicators, sample strategies
  risk/                position sizing rules
  broker/              Broker interface + in-memory PaperBroker
  backtest/engine.py   bar-by-bar backtester (long-only, single symbol)
  api/                 FastAPI routes + dependency wiring
```

### Extending it

- **New strategy**: add a file in `app/strategies/`, subclass `Strategy`, declare `params`, implement `generate_signals`, decorate with `@register`, and import it in `app/strategies/__init__.py`. It shows up in the API and UI automatically.
- **Real market data**: implement `MarketDataProvider` (`history`, `quote`), add it to `PROVIDERS` in `app/data/__init__.py`, and set `ALGO_DATA_PROVIDER`.
- **Live broker**: implement `Broker` and add it to `get_broker` in `app/broker/__init__.py`. This is intentionally not done yet.

## Open design questions (for later)

- Data source and storage (broker feed vs. vendor, tick vs. bar, database for history)
- Event-driven live engine vs. scheduled runs
- Multi-symbol portfolio backtests, shorting, intraday square-off
- Risk limits (max loss per day, exposure caps) and order management
- Persistence for paper/live orders (currently in memory, lost on restart)

## Simulated data notes

Prices are a deterministic mean-reverting random walk per symbol and interval, stable within a day. Intraday and daily series are generated independently, so they don't line up with each other.
