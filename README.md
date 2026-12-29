# Algo Trading Platform

A calls-only trading terminal for NSE cash (INR, swing, long only). The system finds setups and gives the call; you place the trade by hand on Zerodha Kite; everything after entry is managed from the chart and shown as calls.

**The app never places, modifies or cancels an order.** Kite is read-only here, and until the daily Kite login is wired it shows "Kite not connected" with empty lists. Market data is simulated until the NSE data loader is wired.

## Stack

| Part | Tech |
| --- | --- |
| Backend | Python 3.11+, FastAPI, Pydantic |
| Frontend | React + TypeScript (Vite), Tailwind CSS + shadcn/ui, TanStack Table, Lucide, [Lightweight Charts](https://github.com/tradingview/lightweight-charts). UI rules: [DESIGN.md](DESIGN.md) |

## Run it

```bash
# 1. Backend  (http://127.0.0.1:8000, API docs at /docs)
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload

# 2. Frontend (http://localhost:5173), in a second terminal
cd frontend
npm install
npm run dev
```

Tests: `cd backend && pytest`

Deploying the UI (Cloudflare Pages behind Cloudflare Access): see [docs/DEPLOY.md](docs/DEPLOY.md).

## What the screen does

- **Top bar**: symbol, Weekly / Daily / 4H switcher, daily and weekly R-loss meters, Kite status, ₹ P&L toggle (hidden by default) and the Light / Dark theme switch (light by default, kept in the browser).
- **Left rail**: your open positions, each with its current call, then three lists the evening scan fills from all NSE companies: **Universe** (the numbers pass), **Radar** (the company passes, it waits for its price or an open check) and **Opportunity** (a buy for the next open).
- **Center**: the chart with today's live candle and the lines of the call; **Kite account** (positions, holdings, today's orders, trade history); **Journal** (every trade with its R, exit, feelings and notes, plus tilt status).
- **Test**: replays the calls over the past 3 months to 2 years on the Nifty 50 / 250 / 500 with any starting amount: profit after Zerodha charges, CAGR, max drawdown, win rate and every trade. It also compares the old 7-step rules and the live breakout rules with others (`backend/app/backtest/rules.py`), lists every rise of 20% or more with the rule that kept us out (`rallies.py`), shows what those rises had in common (`strong.py`), and tries every way to buy, sell and filter by the market, checked on the half of the period it was not picked on (`lab.py`). None of this changes live calls. The test reads 3 years of Daily candles (`HISTORY_YEARS` in `signals.py`), kept apart from the live ones, so a 2 year test has a full year behind it. Each past day is read with only the candles known that evening; the rules of the replay are in `backend/app/backtest/simulate.py`. Nifty 250 is NSE's Nifty LargeMidcap 250.
- **Right panel**: the same view for every stock on Opportunity and Radar: name and price, what to do (on Radar: why it is there and what it waits for), the buy price, stop-loss, a guide target and the risk to reward, where it is now (zone, premium or discount, setup stage, Weekly and Daily phase), why this stock (profit growth, strength, theme trend), then the checklist. Universe has no prices. The bar at the foot is green (`Buy N on Kite`) or red with the exact rule that stops the trade.
- **Check-in**: when Kite reports a new fill, a short dialog asks how you felt (before, during or after, as fits) and one line of notes, saved to the journal.

## How the calls work

- **Entry call** (`backend/app/picks`): strong single stocks, theme only as a label. *Numbers*, from NSE's daily value and P/E files: worth ₹5,000 to 60,000 crore, profit of the last four quarters up over 25% in a year and 10% in 6 months, ₹5 crore traded a day. *Company*, answered by the app: last quarter's growth, profit coming in as cash, no one-time gain (results at Upstox), the auditor's word and pledged shares (files sent to NSE), no unread bad news. A check without an answer is open: shown, never passed, and no buy until it is answered by a filing or ticked by hand. *Price*: up over 20% in 6 months, and within 10% of the 1-year high. *Buy price* (`timing.py`): six signs say if the price ran too fast (over 15% above the 50-day average, RSI 70 or more, up over 10% in 5 days, up over 20% in 20 days, over 4.5% on an average day, a new 1-year high on twice its volume). With up to two, buy at the next open, at most 5% over the close. With three or more, ask one average day's move under the close for 20 sessions, then buy at the open if it never came. Stocks nearest their 50-day average get the ten places first. Company news is shown and decides nothing.
- **Money**: ten places of 10% of the real Kite account, half of that for the first three months, at most three stocks of a theme, no new buys after the account fell 15% from its peak. A board meeting about a bonus or split is a short trade of at most ₹10,000.
- **Exits**: 20% under the buy; 25% under the best close since; 60 sessions without 5% profit; a yearly profit that no longer grows. A bonus or split trade: +8%, −5% or the fifth session.
- **Older breakout setup** (`ALGO_LIVE_RULE`, `backend/app/calls/breakout.py`): gives no buy calls any more. Its open trades keep their plan, and the Test tab still replays it.
- **New trade**: a BUY fill on Kite is matched to the symbol's entry call, which becomes the trade's plan (half off at T1, rest to the final target, trail behind structure). The risk gate books it; a trade the gate would have refused is still booked (it happened) with the broken rule kept on the record, where the tilt checks see it.
- **Management call**, read from the chart for each open position: exit if the stop traded, the final target traded, or a bearish CHoCH closed on the entry timeframe; book the partial and move the stop to breakeven when T1 trades; after T1, trail the stop below each new higher low after a BOS; otherwise hold. Stops only move toward profit. Each call says what to do on Kite.
- **Lockouts** stay in force: daily / weekly loss limits in R, cooling-off after a loss, a break after losses in a row, the tilt stop, half risk after losing streaks, a note required on a losing trade before the next buy.

## Kite integration

`backend/app/broker/kite.py` is the read-only adapter (Kite Connect Personal: orders, trades, positions, holdings, funds). Kite needs a manual login once a day; the app never stores or automates the password or TOTP. Not wired yet: `KiteAccount` reports "not connected", and every read raises `BrokerNotConnected`. Wiring it means implementing `_get` and the daily request-token exchange; the JSON mapping functions are already in place and tested. `POST /api/kite/sync` then books new fills and queues the check-ins (the UI calls it every minute while connected).

## Backend layout

```
backend/app/
  config.py            settings (env vars prefixed ALGO_: MAX_POSITION_PCT, BROKER, DATA_PROVIDER)
  core/models.py       shared models: Candle, Quote, OrderRequest, Order, Position, Funds, ParamSpec
  data/                MarketDataProvider interface + simulated provider
  analysis/            candles, structure (BOS/CHoCH), liquidity, order blocks, FVG, volume, sessions, order flow,
                       supply/demand, confluence, premium/discount, inducement, breaks, breakers, AMD, OTE,
                       the 7-stage model, multi-timeframe resampling, the full pipeline
  risk/                risk gate (rules + ledger of booked fills), sizing and loss limits, plan rules,
                       psychology guard, tilt
  execution/           order book maths and thin-period / spread checks used by the gate
  broker/              read-only BrokerAccount interface + Kite adapter
  calls/               trade desk (Kite sync, check-ins) and management calls
  picks/               the live setup: profit growth from NSE's files, company checks, the lists, share counts, exits, alerts
  growth/              company filings and results, and the older Multibagger list: results from Upstox, company filings from NSE's RSS files, the evening price check, the slower sell rule
  backtest/            strategy test: past calls per stock (signals) for each rule set (rules), strong stock buys and signs (strong), fallen stock buys on signs of a bottom (setups), signs of large buyers before a rise from NSE's daily delivery file (footprints), momentum ranking with cash rules (strong), missed rallies, combinations, market checks, amounts and extra money, losing trades and the luck check (lab), whether to stay in a falling stock (stay), the replay with money (simulate), Zerodha charges, report
  api/                 FastAPI routes: market data and analysis (routes.py), desk (desk_routes.py)
```

## Open design questions (for later)

- Automatic stop / GTT changes on Kite from the management calls (needs Piyush's decision, a fixed IP and the order API).
- Persistence for plans, fills and the journal (currently in memory, lost on restart).
- Positions bought before the app tracked them get a "No plan" call; adopting them with a chart-derived stop is open.
- NSE 4H is two session blocks (9:15–13:15, 13:15–15:30) for now; awaiting confirmation.
- Real NSE data (EOD files + Kite) in place of the simulated feed.

## Simulated data notes

Prices are a deterministic mean-reverting random walk per symbol and interval, stable within a day. Intraday bars follow NSE hours (weekdays 9:15 to 15:30 IST; holidays are not modelled). Intraday and daily series are generated independently, so they don't line up with each other.
