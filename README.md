# Algo Trading Platform

A starting point for a new stock market strategy and setup: a web UI plus a modular Python backend.

**No live orders yet.** Market data is simulated and orders fill in an in-memory demo broker. Real trades will go through Kite; that adapter is added later behind the same broker interface and risk gate.

## Stack

| Part | Tech |
| --- | --- |
| Backend | Python 3.11+, FastAPI, Pydantic |
| Frontend | React + TypeScript (Vite), Tailwind CSS + shadcn/ui, TanStack Table, Lucide, [Lightweight Charts](https://github.com/tradingview/lightweight-charts) (TradingView's open-source chart library). UI rules: [DESIGN.md](DESIGN.md) |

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

## What the UI does

- **Cockpit**: one screen with a 44px top bar (symbol, Weekly / Daily / 4H switcher, daily and weekly R-loss meters, Kite status), the NSE scanner on the left (Opportunity / Radar / Universe, sorted by 7-stage readiness), the full-height chart with SMC overlay toggles in the middle, and the 7-stage checklist, risk gate verdict and tilt / journal on the right. The tools below open as workspace views in the middle pane. On iPad the side panels become drawers.
- **Chart analysis**: TradingView-style candlestick chart with our own markings drawn on top: swing points (HH / HL / LH / LL), BOS and CHoCH with the broken level, candle types, and internal-structure layers. Hover a candle to see its measurements and the four-question checklist; click to pin it. Every threshold is editable in the left panel. See [Chart analysis rules](#chart-analysis-rules).
- **Backtest**: pick a strategy, tune its parameters, run it on a symbol, and see return, drawdown, win rate, the equity curve and every trade.
- **Risk** and **Trade management**: position sizing, stop checks, loss limits, written trade plans, management styles and the journal (videos 20-21).
- **Orders**: market/limit orders through the risk gate (a written plan is required for a buy) on the demo broker; positions, funds, order book, cancel, reset.

## Backend layout

Each layer sits behind a small interface so it can be replaced once the real design is decided.

```
backend/app/
  config.py            settings (env vars prefixed ALGO_)
  core/models.py       shared domain models: Candle, Quote, Signal, Order, Position, Funds
  data/                MarketDataProvider interface + SimulatedDataProvider
  strategies/          Strategy interface, registry, indicators, sample strategies
  risk/                position sizing rules
  broker/              Broker interface + in-memory DemoBroker (Kite adapter later)
  analysis/            candle analyzer (candles.py), market structure engine (structure.py), liquidity (liquidity.py), order blocks (orderblocks.py), fair value gaps (fvg.py)
  backtest/engine.py   bar-by-bar backtester (long-only, single symbol)
  api/                 FastAPI routes + dependency wiring
```

### Extending it

- **New strategy**: add a file in `app/strategies/`, subclass `Strategy`, declare `params`, implement `generate_signals`, decorate with `@register`, and import it in `app/strategies/__init__.py`. It shows up in the API and UI automatically.
- **Real market data**: implement `MarketDataProvider` (`history`, `quote`), add it to `PROVIDERS` in `app/data/__init__.py`, and set `ALGO_DATA_PROVIDER`.
- **Live broker**: implement `Broker` and add it to `get_broker` in `app/broker/__init__.py`. This is intentionally not done yet.

## Chart analysis rules

Both analyzers are pure functions over a list of candles (`app/analysis/`), so they run the same on simulated data now and on any real feed later. Endpoints: `GET /api/analysis/params` (every setting with its default) and `POST /api/analysis` (candles + analysis for a symbol).

### Candle analyzer (video 4)

Per candle: body, upper wick, lower wick, range (absolute and as a share of the range), and where it closed inside its range.

The video gives no numbers, so these are standard textbook defaults. All are editable in the UI.

| Setting | Default | Meaning |
| --- | --- | --- |
| `doji_max_body_pct` | 0.10 | Doji: body is at most 10% of the range. Doji is checked first, so a doji is never also a hammer. |
| `marubozu_min_body_pct` | 0.90 | Marubozu: body is at least 90% of the range (wicks together at most 10%). |
| `hammer_wick_body_ratio` | 2.0 | Hammer: lower wick at least 2x the body. Inverted hammer: upper wick at least 2x the body. |
| `hammer_max_other_wick_pct` | 0.10 | ...and the opposite wick at most 10% of the range. |
| Engulfing | (no setting) | Body fully covers the previous candle's body, opposite colour, and is bigger. |
| `lookback` | 10 | Candles that count as "recent" for checklist questions 1 and 3. |
| `large_body_ratio` / `small_body_ratio` | 1.5 / 0.5 | Body vs the recent average body: large (decisive) / small (contested). |
| `rejection_wick_pct` | 0.30 | A wick of 30%+ of the range is reported as a rejection (question 4). |
| `momentum_run` | 3 | Context: this many same-colour candles with growing bodies (expanding conviction) or shrinking bodies (losing momentum). |
| `trend_lookback` / `exhaustion_wick_pct` | 5 / 0.50 | Context: a wick of 50%+ of the range after a 5-candle decline (lower wick) or rally (upper wick) is flagged as the first sign of exhaustion, not a reversal by itself. |

Four-question checklist, answered for every candle:
1. Where did it open relative to recent price? (gap vs previous close, position in the recent range)
2. Where did it close relative to its own range? (upper / middle / lower third)
3. How large is the body compared to recent candles? (multiple of the recent average)
4. What do the wicks tell you about where price was rejected?

Shapes only: the analyzer names hammer and inverted hammer by shape. The video says they only matter at key levels and with volume; that filter comes when key levels are built. On simulated data each candle opens at the previous close, so engulfing shows up very often; those two markers start switched off on the chart.

### Market structure engine (video 7)

| Rule | Implementation |
| --- | --- |
| Swing high / low | High above the highs of `swing_length` candles on each side, lows mirrored. Default follows the timeframe (video 8): 3 on Daily, 2 on 4H and below (`swing_length` = 0 means "by timeframe"; set a number to override). Left side must be strictly lower, right side may tie. A swing only counts once those right-side candles have closed, so nothing looks ahead. `strength` = how many candles each side it dominates (more = more significant). |
| Labels | Each swing high is HH / LH (EH if equal) vs the previous swing high; lows HL / LL (EL). |
| State | Starts *ranging*. Turns bullish when the latest swings read HH + HL, bearish on LH + LL. |
| BOS | A candle **close** beyond the most recent unbroken swing in the trend direction (swing high in an uptrend, swing low in a downtrend). A wick alone does not count. |
| CHoCH | A candle close through the most recent swing against the trend (last higher low in an uptrend, last lower high in a downtrend). |
| Warning vs reversal | One CHoCH is a warning; the trend stays. `choch_to_reverse` (default 2) CHoCHs in a row with no BOS in between is a confirmed reversal and flips the trend. A BOS resets the count. A CHoCH only counts once it has held beyond its level for `snapback_candles` (3) closes, so the flip happens on that candle; a CHoCH that closes back inside first is a sweep and is not counted (decided by Piyush). |
| While ranging | Closes beyond swings are not labelled BOS/CHoCH. |

### Trading psychology (video 22)

Code: `app/risk/psychology.py`, **Psychology** tab. The aim is a system where fear and greed never get a vote.

| Guardrail (risk gate, any broker) | Default |
| --- | --- |
| Step away after losses in a row | `pause_after_losses` 2 (same IST day; 0 = off): new buys paused until the next session |
| After a big win | `big_win_r` 2R; `after_big_win` 1 = no sizing up (risk % capped at the winning trade's), 2 = stop for the day, 0 = off |
| Overtrading | `max_new_trades_day` 3 (0 = off) |
| Loss limits | -3R day / -6R week, as before |

- **Feelings in the trade journal**: each trade journal row (Trade management tab, `GET /api/broker/journal`) carries how you felt before / during / after (calm, anxious, frustrated, excited) next to its result, exit and flags. The emotional fingerprint sits under the journal and shows average R, win rate and fear/greed flags per feeling, and says when it becomes meaningful (`fingerprint_trades` 20).
- **Fear / greed flags** from the trade record: skipped a plan right after a loss, sold a winner before the first target for no written reason, stop inside the invalidation level or under 0.5 average ranges, breakeven before a BOS, late fill (≥ `late_entry_r` 0.25R past the plan); oversizing (orders refused over 1R), target moved mid-trade, chasing (< `chase_min_rr` 2R left at the fill), holding a loser (tried to widen the stop, or closed beyond `loser_beyond_r` 1.1R), trading again the same day after a big win.
- **One setup, three traders**: the video's example in INR (entry ₹6,400, stop ₹6,320, target ₹6,640). Fearful -1R, greedy +0.25R of her own 4% risk (+1R in 1% units, and a size delivery can't fund), planned +3R.
- **R, not money**: live rupee P&L is hidden by default (toggle in the top bar, kept in the browser); the Orders tab shows realised R for the day and week instead.

### Revenge trading and tilt (video 23)

Code: `app/risk/tilt.py`, the risk gate, the **Psychology** tab and the trade journal on **Trade management**.

| Gate rule (any broker) | Default |
| --- | --- |
| Cooling-off after a loss | `cooldown_minutes` 60 (swing pace; 0 = off): no new buy for an hour after a losing close |
| Fast re-entry window | `reentry_minutes` 120: a buy within 2 hours of a loss counts as a tilt sign |
| Half risk after losses in a row | `halve_after_losses` 2: risk halved until the next win (the streak counts across days) |
| Journal sentence after a loss | `journal_after_loss` 1, at least `journal_min_chars` 15 characters on the losing trade's journal row before the next buy |
| Stop at tilt signs | `tilt_stop_signs` 2: two or more signs on a new buy refuse it and end the day |
| Recovery day | the first trading day after a tilt-stop day or a day that hit the daily loss limit runs at `recovery_risk_factor` 0.5 |
| Personal trigger rules | editable list; default "stopped by a few points" = 60-minute break (actions: break, stop for the day, half risk) |

- **Seven warning signs**: five are read from the order (size up after a loss, re-entry within the window, low-quality setup = grade C/D or no grade and no invalidation, pre-trade checklist not ticked, money-recovery words in the plan). Physical tension and arguing with the market are ticked by hand on the journal row.
- **Plan / Tilt tags** on each journal row, with a suggested tag from the signs, plus the triggers you noted.
- **Maths of tilt**: doubling-down calculator (the video's 1%/2%/4%/8% run on ₹10 lakh = ₹1.5 lakh lost, -15%, 17.65% needed to recover vs -4% for four normal 1% losses) and revenge vs planned after a -1R stop-out in INR (revenge entry ₹6,450, stop ₹6,420 at 3% risk takes the day to -4R; the planned ₹6,400 trade ends the day at +2R or -2R).

### Broker-agnostic risk gate (videos 20-21)

Real trades will go through Kite; that connection is added later. Every broker is wrapped in `RiskGate` (`app/risk/gate.py`) behind the same `Broker` interface, so the risk rules stay the same when a Kite adapter (`app/broker/kite.py`, `ALGO_BROKER=kite`) is plugged in. Today the gate wraps the in-memory `DemoBroker`, which is only the test and demo implementation. No live orders are wired.

A BUY must execute a written trade plan (`plan_id`) that is still "planned", risk at most 1R, need no more than the max position size, and come before any loss limit is hit. Sells always pass; an exit that is not a pre-written reason is flagged. Endpoints live under `/api/broker/...`.

### Risk management (video 20)

Code: `app/risk/rules.py`, endpoints in `app/api/risk_routes.py`, **Risk** tab. NSE delivery pays the full amount, so no leverage is assumed.

| Rule | Default |
| --- | --- |
| Risk per trade (1R) | `risk_pct` 1% of current equity (allowed 0.5 to 2%), recomputed after every result |
| Position size | risk amount ÷ stop distance, whole shares rounded down; cut by available cash and `max_position_pct` 50% of equity (the cut is shown and can only lower the risk). Set `ALGO_MAX_POSITION_PCT=25` for live NSE delivery, or change it at runtime on the Risk tab: less than 1R on a very tight stop beats concentrated overnight gap risk |
| Stop | from structure: beyond the invalidation level and sweep wick + `stop_buffer_pct` 0.05%. Rejected if on the wrong side, inside structure, or widened; flagged if more than `far_beyond_ranges` 1 average range past structure (looks like a fixed distance) or closer than `min_stop_ranges` 0.5 average ranges to entry (noise) |
| Loss limits | `daily_limit_r` 3R and `weekly_limit_r` 6R of realised losses (IST day, ISO week); the risk gate refuses new buys once hit |

Calculators: losing streak (10 losses at 1% = -9.6%, at 10% = -65.1%), gain needed to recover (50% → 100%, 65% → 186%), expectancy (40% wins at 2R = +20R per 100 trades). The video's BTC example is a test, in dollars (0.125 / 0.25 BTC) and in INR whole shares (₹10 lakh, entry ₹6,400, stop ₹6,320 → 125 shares, ₹10,000 risk, target ₹6,640 = +3R). "Chart setups in R" replays the meaningful confluence setups one at a time, each sized from equity at its entry.

### Trade management (video 21)

Code: `app/risk/management.py`, **Trade management** tab.

| Rule | Default |
| --- | --- |
| Trade plan | entry, structural stop, targets (each with the % it closes), management rules, written before the order; locked when the order fills |
| Stop mode | `breakeven_after_bos`: breakeven only after a close beyond `breakeven_level` (or, if blank, the first BOS in favour on the entry timeframe). Also `leave` and `trail_structure` (below each newly confirmed higher low + `trail_buffer_pct` 0.05% after each BOS in favour). Stops only move toward profit |
| Partials | e.g. 50% at +1R; the maths card shows full hold vs partial for "target hit" (3R vs 2R) and "1R then back to breakeven" (0R vs 0.5R) |
| Early exits | close back through the zone (`exit_zone_close`), opposing CHoCH on the entry timeframe (`exit_on_opposing_choch` on), a scheduled event the next session (`news_dates`, empty by default: add RBI policy, Budget, results dates), time stop `time_stop_candles` 12 unless +`time_stop_progress_r` 1R was reached |
| Mistakes | widened stop and moved target are refused once open; breakeven before a BOS and managing on another timeframe are warnings; an exit for no pre-written reason is flagged (and "cutting a winner short" if it was in profit) |

The lifecycle simulator replays a plan candle by candle (stop before target if one candle touches both; close-based rules act at the close). The video's example in INR is a test: A ends at +2.01R (62 + 63 whole shares), B at +0.50R. The styles table replays the chart's setups under four styles; the journal groups closed trades by style. The video says to run one style for 30 to 50 trades before judging it.

### Premium vs discount (video 24)

Code: `app/analysis/premium_discount.py`, the **Premium vs discount** panel and chart shading on **Chart analysis**, "Location and R" on the **Risk** tab.

1. **Range** from the most recent impulse leg that broke structure, using the existing structure engine. Bullish BOS: from the lowest low between the broken swing high and the break candle (the higher low the leg launched from) to the highest high since the break, fixed once a swing high forms. Bearish mirrored. A CHoCH that confirmed a reversal also starts a range (`include_reversal` 1). Every new break redraws it; a close beyond the leg's start breaks it (stale: wait).
2. **Equilibrium** at `equilibrium_pct` 50%: above = premium (red shading), below = discount (green). Only 0 / 50 / 100 are drawn.
3. **Half-range filter, trend first**: uptrend + discount = look for buys, downtrend + premium = look for sells, otherwise wait. Also wait when the range points against the trend or the higher timeframe disagrees.

| Where it feeds in | How |
| --- | --- |
| Order blocks, S/D zones, FVGs | `pd_location` (discount / premium / straddles) and `pd_weight` when the zone formed: high = correct half of a range pointing its way, medium = across 50% (or right half, range against), low = wrong half |
| Confluence (video 19) | Part of the Level framework, not a sixth factor (same swings). The "discount/premium" checklist item now uses the impulse range. A zone in the wrong half adds a reducer and the setup is "cut size or pass" (`wrong_half_reducer` 1). Each setup shows the video's 5 questions |
| Risk gate | A plan may carry `range_low` / `range_high`. With `location_rule` 1 a buy above the range's 50% (premium) is refused |

Warnings for the five mistakes: stale range (price closed beyond the leg's start), ignoring the trend (range vs higher timeframe), equilibrium is not a wall (price within 5% of the 50% line), mixed timeframes (charts at or below `ltf_max_minutes` 60 are entry charts: draw the range on Daily / 4H), and a leg still extending. Drawing the wrong range and forgetting to update it can't happen here because the range is drawn automatically on every break.

Examples (the video's Bitcoin 4H trades shown on an NSE stock, Daily, same R; the Risk tab shows both): Trader A buys ₹1,550 in premium of a ₹1,200–1,600 leg with a ₹60 stop → 0.83R; Trader B buys ₹1,340 in discount with the same stop → 4.33R. The full example: OB ₹1,300–1,350 in discount, sweep, entry ₹1,340, stop ₹1,280, target ₹1,580 = 4R; 166 shares at 1% of ₹10 lakh (₹2.2 lakh position, inside the 50% cap).

### Inducement (video 25)

Code: `app/analysis/inducement.py`, the **Inducement** panel and IDM marks on **Chart analysis**, the early-vs-patient table on the **Risk** tab.

- **Real POI first**: for the live premium/discount range, the nearest valid order block or supply/demand zone in the trade direction, in the correct half, still untouched. Without one nothing is called inducement.
- **Candidates**: internal (minor) swing lows after the range's break, above the POI (highs for a downtrend). Signs: first pullback after the BOS; too obvious (holds `obvious_strength` 3+ candles each side, or the third touch of a rising trendline within `trendline_tolerance` 0.15 average ranges); in premium; a better untouched zone beyond it; equal lows within `equal_pct` 0.1% (a double bottom counts here, not twice). `min_signs` 2+ with a real POI = inducement.
- **Golden rule**: no inducement, no entry. States: no zone → no inducement → wait for the sweep → swept, wait for the zone → at the zone → entry on a candle that closes back out of the zone in the trade direction (can be the same candle as the wick into it). A close through the zone invalidates; a run to a new high without the sweep is "missed" (don't chase).
- **Stop and target**: stop beyond the whole zone and the lowest wick since price reached it + `stop_buffer_pct` 0.05%, never at the inducement. Target `target_buffer_pct` 0.3% short of the nearest untaken buy-side pool, else the range high. R:R ≥ `min_rr` 3 flagged.
- **Confluence**: a swept inducement in front of the zone counts in the Liquidity framework (it is a liquidity grab), not as a new factor. A zone that holds a labelled inducement level with a better zone beyond it gets a "looks like inducement" reducer.
- **Risk gate**: plans may carry `inducement_level`; with `inducement_rule` 1 a buy at or above it is refused (buying the bait).
- **Example** (NSE stock, Daily, same R as the video's Bitcoin trade): early buyer ₹1,480 on the neat higher low at ₹1,460 (premium), stop ₹1,450 → swept, -1R; patient trader ₹1,340 at the discount OB after the sweep and a reaction, stop ₹1,280, target ₹1,580 → +4R. Both risk ₹10,000 and fit the 50% cap.

### Breaker and mitigation blocks (video 26)

Code: `app/analysis/breakers.py`, the **Breaker and mitigation blocks** panel and BB / MB boxes on **Chart analysis**, the breaker vs mitigation table on the **Risk** tab.

- **Detection** (bullish; bearish mirrored): a bullish BOS or CHoCH closes above a swing high. Look left up to `look_left` 5 candles from that swing for the last up candle: the old bearish order block. The zone is its full high-to-low.
- **Breaker vs mitigation**: the pullback low between the swing high and the break vs the swing low before the high. Lower low (sell-side swept) = breaker; higher low = mitigation block (lower confidence).
- **Displacement** (required for a valid zone): within `displacement_window` 3 candles up to the break, a candle with range ≥ `displacement_ranges` 1.2 average ranges and body ≥ `displacement_body` 50%, and the break candle closes beyond the zone. Otherwise the zone is kept but marked weak.
- **Returns**: each visit is a touch; first return strongest; `depleted_touches` 3 = depleted (faded); a close through the far edge invalidates. Entries only on the first `max_entry_touch` 2 returns.
- **Entry**: a candle in the trade direction that closes back beyond the zone's middle. Stop beyond the full zone and the touch's wick + `stop_buffer_pct` 0.3% (liquidity buffer). Target `target_buffer_pct` 0.15% short of the nearest untaken opposing pool, else the range extreme. "Take" needs displacement, the zone in discount (premium for shorts), the higher timeframe not against, R:R ≥ `min_rr` 3; a mitigation block also needs a swept inducement (extra confluence) and is "take, half size" (`mitigation_size` 0.5).
- **8-question checklist** per return; grade A–D from it, one grade lower for a mitigation block.
- **Confluence**: breaker / mitigation returns are scored as zones (`include_breakers` 1). Level = a breaker with displacement; a mitigation block adds a reducer. Location, inducement and sweeps stay in their own frameworks, so nothing is counted twice.
- **Risk gate**: a plan can say `zone_kind` breaker / mitigation; a mitigation plan is capped at `mitigation_risk_factor` 0.5R.
- **Example** (the video's Bitcoin 4H trade shown on an NSE stock, Daily, same R; the Risk tab shows both): swing low ₹1,280 → high ₹1,460 (OB ₹1,420–1,460) → sweep to ₹1,240 → displacement to ₹1,700; range 50% ₹1,470, so the breaker is in discount. Entry ₹1,450, stop ₹1,390, target ₹1,690 = 4R, 166 shares (₹2.4 lakh, inside the 50% cap). Mitigation variant (higher low ₹1,320): same prices at half risk.

### Confluence scoring (video 19)

Code: `app/analysis/confluence.py`. Every confirmed test of a zone (supply/demand zone, valid order block, fair value gap) is scored on the video's five core factors. Each factor is one independent framework and counts at most once.

| Factor | Met when |
| --- | --- |
| Structure | higher-timeframe trend at the entry agrees with the trade (closed HTF candles only) |
| Level | the zone itself is significant: S/D quality high or medium, a valid OB, or a strong / volume-confirmed FVG |
| Liquidity | a sweep in the trade direction within `sweep_lookback` 10 candles before the entry that did not break through |
| Time | entry in the NSE opening or closing hour. Only on 1H and below; n/a on 4H and Daily (swing default) |
| Reaction | the confirming candle closes in the trade direction with body ≥ `weak_body_pct` 40% of its range, or an internal CHoCH |

**Avoiding double counting.** The video's 8-factor bullish example is shown as a checklist (mirrored for bearish setups), but its items are grouped into the five frameworks above and only the frameworks are counted. Nested OB and discount/premium pricing belong to Level (same zone and swing data); since video 24 a zone in the wrong half of the impulse range is also a reducer. LTF CHoCH/BOS and the rejection close both belong to Reaction (same candles). A zone born from a BOS is structure on the same chart, so it is not counted again on top of the HTF trend. Volume never adds a factor; it only appears as a reducer, because it already feeds the FVG level test.

| Setting | Default |
| --- | --- |
| Meaningful confluence | `min_factors` 3 independent factors met, at most 1 reducer, not against HTF; otherwise "cut size or pass" |
| Grade | A = 4+ met, no reducers; B = 3+ met, ≤ 1 reducer; C = 2+ met, ≤ 1 reducer; else D |
| Reducers | against HTF structure; stale zone (visit ≥ `stale_visit` 2, or weakened); low volume (lull segment intraday, or confirming candle volume ≤ 0.8x average on swing); weak reaction |
| 8-factor item 2 | BOS within `bos_window` 5 candles of the zone's departure |
| Stop | beyond the whole zone, the visit's wicks and the sweep wick, plus `stop_buffer_pct` 0.05% |
| Target | nearest of: opposing S/D zone, untaken chart swing, untaken HTF swing; R:R ≥ `min_rr` 3.0 flagged |
| Candidates | `include_obs` 1, `include_fvgs` 1 (set 0 to score S/D zones only) |

The Analysis page shows the 6-step workflow (HTF bias, zone, liquidity, time, LTF reaction, execution) and a setups table, with A/B/C/D grade circles on the chart. Analysis only, no orders.

### Supply and demand zones (video 18)

Code: `app/analysis/supplydemand.py`. Zones are price ranges, not lines; any part can react.

| Rule | Default |
| --- | --- |
| Significant move (departure) | ≥ `displacement_ratio` 2.0 average ranges within `max_departure_candles` 3 same-direction candles; following same-direction large candles extend it |
| Origin | the last candle before the move plus earlier basing candles (body ≤ `base_body_ratio` 0.6 average ranges), up to `max_base_candles` 6 |
| Boundaries | Supply: top = highest high of the origin, bottom = lowest close. Demand: bottom = lowest low, top = highest close |
| Quality (n/3) | aggressive departure (avg body ≥ `aggressive_body_pct` 60%), strong move (≥ `strong_move_ratio` 3 avg ranges), short time at origin (≤ `short_base` 2 candles). 3 = high, 2 = medium, else low |
| Freshness | each return into the zone is a visit; fresh → visited n× → weakened when visit `weakened_visits` (3)+ has no strong reaction (≥ `reaction_ratio` 1 avg range away within `react_window` 5); a close through invalidates |
| Nested order block | a valid OB of the same direction inside the origin gives the sharper "OB entry" box |
| Execution | within `confirm_window` 5 candles of a visit: rejection candle (close ≥ `rejection_close` 0.67 toward the trade), close back out of the zone, or internal CHoCH (lower-timeframe proxy). Entry on that close, stop beyond the whole zone incl. wicks (+`stop_buffer_pct` 0.05%), target the next opposing zone or untaken swing, `min_rr` 2.0 flagged. Hypothetical outcome only |

### Order flow through candles (video 17)

Code: `app/analysis/orderflow.py`. Confirmation only, never a signal. Body size reuses the candle settings (large ≥ 1.5x / small ≤ 0.5x the recent average body, wick ≥ 30% of range) and volume reuses the volume settings (high ≥ 1.2x / low ≤ 0.8x average).

- **Per candle** (the video's table): large bullish / bearish body, small body, long upper / lower wick. A long wick on a live key level (untaken swing, valid OB, live FVG within `level_tolerance` 0.25 avg ranges) = active defense. Large candle + high volume = genuine commitment; + low volume = thin, reversal-prone. Aggressive = large body with a leading wick ≤ `tiny_wick_pct` 15%.
- **Absorption**: ≥ `absorption_min_candles` 4 candles within `absorption_max_range` 1.5 avg ranges at a key level; the first close outside within `breakout_window` 10 gives the direction (the absorbing side).
- **Reaction at key levels** (`approach_candles` 3, `resolve_candles` 5): shrinking bodies then a wick ≥ `defense_wick_pct` 40% = defense; aggressive candles toward the level on high volume with no rejection = unchallenged (likely to break); an OB closed straight through with no reaction = defender exited; **conflict warning** when structure expects the level to hold (OB/FVG in its direction, or a swing on the trend side) but flow is unchallenged.
- **Five-question checklist** for every candle in the candle panel.

### 4H on the single chart

The Chart analysis page now has 4H (swing view: Daily / 4H). NSE 4H = two session blocks built from 1H bars (9:15–13:15, 13:15–15:30), with the higher timeframe (Daily) resampled from the same bars.

### Multi-timeframe analysis (video 16)

Code: `app/analysis/mtf.py`, the **Multi-timeframe** tab and `POST /api/mtf`. Three tiers with one job each: **Higher** = context only (bias + key levels), **Medium** = structure and zones of interest, **Lower** = entries only. Analysis only, no orders.

| Preset | Higher / Medium / Lower | Note |
| --- | --- | --- |
| **Swing (default)** | Weekly / Daily / 4H | Piyush trades swing, not intraday |
| Intraday (secondary) | Daily / 4H / 1H or 15m | |
| Scalp (secondary) | 4H / 1H / 15m or 5m | |
| Custom | any three, higher to lower | e.g. Daily / 1H / 15m fits NSE ratios better |

- **One price series**: all tiers are resampled from the lowest one (1h for swing), so levels line up across charts. Each tier only uses higher-tier candles that had closed by its own candle's close.
- **NSE 4H** (open question, needs Piyush's confirmation): two session blocks, 9:15–13:15 and 13:15–15:30 IST (`four_hour_split` 1315). So one NSE Daily is only 2 x 4H candles.
- **Ratio check**: the median count of lower candles per upper candle on NSE hours vs the video's 4x–6x. Weekly/Daily = 5 ✓, but Daily/4H = 2 ✗ with the two-block 4H, which the page flags.
- **Higher tier**: bias (HH/HL, LH/LL, ranging) and key levels (last 3 swing highs/lows, last BOS levels) drawn on the lower chart.
- **Zones of interest**: valid order blocks and FVGs on the medium tier (and the higher tier, `use_higher_zones`), live until invalidated.
- **Lower-tier entry**: price enters a zone, then within `confirm_window` (12) candles a lower-tier CHoCH, BOS in the trade direction, or rejection candle (closes that way, close in the top/bottom third). Entry at that close.
- **Stop** beyond the zone or the sweep wick, whichever is further, plus `stop_buffer_pct` (0.05%). **Target**: the nearest significant (held 3+ candles) medium or higher swing still ahead of price (not already traded through), plus the next higher-tier swing as a second target. R:R of `min_rr` (1:3) or better is flagged ✓.
- **Alignment score** (0–3): higher agrees + medium agrees + lower confirmed. With `require_alignment` on, only 3/3 setups are taken; others are listed as skipped, with a warning when both upper tiers point the other way. The page also shows the current alignment and warns when the lower tier opposes the top two.

### NSE trading sessions (video 15)

Optional, intraday only, off by default (Piyush trades swing). Code: `app/analysis/sessions.py`. The video covers forex's Asian, London and New York sessions. Piyush asked for the Indian equity cash market, which has one session (9:15 to 15:30 IST, weekdays), so the ideas are mapped onto parts of that day. Intraday charts only; all times are bar start times in IST and all are editable.

| Video idea | NSE adaptation (default) |
| --- | --- |
| Sessions differ in volume, volatility and behaviour | Segments: **opening** 9:15–10:15 (news reaction, whipsaws, wait for it to settle), **morning** 10:15–11:30 (direction forms), **midday lull** 11:30–13:30 (thin, ranging), **afternoon** 13:30–14:30 (Europe opens around 13:30 IST), **closing hour** 14:30–15:30. |
| Two filter questions: which session, and does it suit my setup? | Each segment says whether it suits breakouts and range sweep entries: breakouts suit morning, afternoon and closing; sweep entries suit opening (once the range has formed) and morning. The lull suits neither. |
| Asian range whose high/low trap stops | **Opening range** (`opening_range_minutes` 15, can be 30) and the **previous day's high/low** (`use_prev_day` 1). |
| London-open Asian range sweep | After the range forms and before `setup_until` (11:30), price trades beyond the range high or low, then within `recovery_candles` (3) a candle closes back inside = **entry** at its close. If no candle closes back inside, it is a breakout, not a sweep. |
| Stop beyond the sweep extreme | Stop `stop_buffer_pct` (0.05%) beyond the most extreme price of the sweep. |
| Target opposite boundary or next structural level, 1:2 or better | Target = opposite range boundary; also the next confirmed external swing beyond it. R:R for both; `min_rr` (2.0) or better is flagged ✓. |

Each setup also shows the session it fired in, the sweep candle's volume vs average (video 14), and a **hypothetical** outcome from the same day's later candles (target, stopped, or end of day; a candle that touches both counts as stopped). Nothing places an order.

On 1h charts the bars are too coarse for a 15-minute opening range, so only previous-day ranges are used. Sample intraday data now follows NSE hours (weekdays 9:15–15:30 IST, no holiday calendar) with more volume and movement near the open and close.

### Volume (video 14)

Code: `app/analysis/volume.py`. Volume measures participation, not direction or who traded, so it **never creates a signal on its own**. It only confirms or questions what the structure already shows.

| Read | Rule |
| --- | --- |
| Per candle | Price up/down = close vs previous close. Volume up = at least `high_ratio` (1.2) x the average of the last `lookback` (20) candles; volume down = at most `low_ratio` (0.8) x; in between = no read. |
| Four combinations | Uptrend, as in the video's table: up + volume up = continuation, up + volume down = exhaustion warning, down + volume up = counter-trend conviction, down + volume down = healthy pullback. Downtrend: mirrored. Ranging: only the conviction read, no pullback or exhaustion label. Each is marked aligned or diverging with structure. |
| BOS / CHoCH | Expanding volume on the break candle = confirms (stronger defence on a retest); low volume = questions (thin participation). The BOS/CHoCH strength check keeps its own volume setting under CHoCH. |
| Sweep | Volume at least `sweep_ratio` (1.5) x average plus a recovery = confirms (liquidity absorbed). Low volume, or price breaking through afterwards = questions. |
| FVG | High-volume displacement candle = confirms (stronger imbalance); low volume = questions. |
| Volume profile | Volume per price row for the candles on screen (`profile_bins` 24). Rows at least `hvn_ratio` (1.5) x the average row are high-volume nodes (price tends to slow down); rows at most `lvn_ratio` (0.5) x are low-volume nodes (price tends to move fast). POC = busiest row. **Approximated from candle data:** each candle's volume is spread evenly over its high-low range, because we have no tick or order-book data. |
| 3-step summary | For the latest key candle (BOS, CHoCH, sweep or FVG): 1) its volume, 2) vs the average (expanding / declining), 3) aligned or diverging with structure, plus the count of recent exhaustion warnings. |

On the chart: brighter volume bars are above average and faint ones below; `vol✓` / `vol?` on BOS, CHoCH, sweep and FVG labels; the profile is drawn as horizontal bars on the right (gold = HVN, faint = LVN) and recomputes as you scroll.

### Fair value gaps (video 13)

Code: `app/analysis/fvg.py`.

- **FVG**: three candles where candle 3 doesn't overlap candle 1. Bullish: candle 3's low is above candle 1's high, and the zone runs from candle 1's high to candle 3's low. Bearish is the mirror. The gap is known once candle 3 closes.
- **Size filter**: gaps smaller than `min_size_ratio` (0.3) average ranges are dropped, to avoid tiny-gap fog.
- **Strength, four factors** (strong with `strong_score` 3 of 4):

| Factor | Passes when (default) |
| --- | --- |
| Displacement size | Middle candle's body is at least `displacement_ratio` (1.5) average ranges |
| Timeframe | Chart timeframe is at least `min_timeframe_minutes` (240 = 4H), so 4H, Daily and Weekly pass |
| Structural context | Gap is in the direction of the higher-timeframe trend (chart trend if HTF is off) **and** there's a BOS in that direction within `bos_window` (3) candles |
| Freshness | Untouched since it formed |

- **Mitigation**: price enters the zone and rejects it (closes back beyond the near edge, or an engulfing candle). Full penetration isn't needed; the depth of entry is reported.
- **Partial mitigation**: price entered and left without a clear reaction. The gap stays live but loses the freshness factor, so it is downgraded.
- **Invalidation**: a close through the far edge.
- **OB + FVG confluence**: an order block is linked to the gap its displacement left, plus any nearby same-direction gap overlapping its zone. The combined zone gets a gold "OB+FVG" box. The order block's imbalance criterion now uses these gaps (same size filter) instead of the earlier placeholder.

| Setting | Default |
| --- | --- |
| `lookback` | 10 candles |
| `min_size_ratio` | 0.3 average ranges |
| `displacement_ratio` | 1.5 average ranges (middle candle body) |
| `min_timeframe_minutes` | 240 |
| `bos_window` | 3 candles |
| `strong_score` | 3 of 4 |

### Order blocks (video 12)

Code: `app/analysis/orderblocks.py`.

- **Order block**: the last opposite candle before a sharp displacement (last bearish candle before an up-move = bullish OB, and the mirror). The zone is that candle's full high to low. A candle only counts as an OB if the displacement is large: up to `max_displacement_candles` (3) consecutive candles in the move's direction that carry price at least `displacement_ratio` (1.5) average ranges beyond the OB candle. The OB is known once that leg has closed.
- **Validity: three criteria**, all three needed by default (`min_criteria` 3). With fewer it is shown as a dimmed "ob?" candidate.
  1. Displacement with expanding volume: the leg's average volume is at least `volume_ratio` (1.2) times the 10-candle average.
  2. Imbalance: the move leaves a fair value gap that passes the FVG size filter (see Fair value gaps).
  3. Structural location: the move caused a BOS within `bos_window` (5) candles, or the OB sits within `location_tolerance` (0.5) average ranges of a prior swing low/high, or it comes within `sweep_window` (3) candles after a liquidity sweep in the same direction.
- **Mitigation**: the first return into the zone. Reaction on that candle: wick into the zone and close beyond the near edge (**wick in, close away**), or an **engulfing** candle, means held. Closing away only on a later candle is held but **slow** (not a clean rejection).
- **Invalidation**: a close through the far edge (below a bullish OB's low, above a bearish OB's high). A wick through it is not enough.
- **Location + Structure + Reaction**, scored at the return: location = criterion 3; structure = the OB's direction matches the higher-timeframe trend (the chart's own trend if HTF is off); reaction = a clean reaction on the touch candle. Shown as "OB held n/3".
- Each OB also carries the HTF alignment flag (with, against, or HTF ranging) at the touch, or as of now if untouched.

| Setting | Default |
| --- | --- |
| `lookback` | 10 candles for average range and volume |
| `max_displacement_candles` | 3 |
| `displacement_ratio` | 1.5 average ranges |
| `volume_ratio` | 1.2x average volume |
| `bos_window` | 5 candles |
| `location_tolerance` | 0.5 average ranges |
| `sweep_window` | 3 candles |
| `min_criteria` | 3 of 3 |

### Liquidity pools and sweeps (video 11)

Code: `app/analysis/liquidity.py`. Pools come from the external swings (same swing size as the structure).

| Pool | Where | Chart |
| --- | --- | --- |
| Buy-side liquidity (BSL) | Above a swing high (buy stops of short sellers) | pink line, "BSL" |
| Sell-side liquidity (SSL) | Below a swing low (sell stops of long traders) | cyan line, "SSL" |
| Equal highs / lows | 2+ swing highs (lows) within `equal_tolerance_pct` of each other, merged into one pool at the outermost price | thicker line, "EQH ×n" / "EQL ×n" |
| Round numbers | Multiples of `round_step` near the last price | dotted grey price lines |

A pool exists from the candle its swing is confirmed until a candle trades beyond it by more than the tolerance. That candle is classified:

- **Sweep**: wick on that side at least `sweep_wick_pct` of the candle's range and a strong opposite close (a sell-side sweep closes in the upper `sweep_close_location` part of its range), closing back inside the pool level. Marked "SSL sweep" / "BSL sweep" / "EQH sweep".
- **Tapped**: traded beyond and closed back inside, without the long wick or strong close.
- **Broken**: closed beyond the level (the orders were run, not swept).

After a sweep, the same window as the CHoCH snap-back (`snapback_candles`, 3) decides whether the rejection **held** (✓, no close back beyond the pool) or price **broke through** (✗).

| Setting | Default |
| --- | --- |
| `equal_tolerance_pct` | 0.1 (% of price) |
| `min_touches` | 2 |
| `sweep_wick_pct` | 0.4 (share of the candle's range) |
| `sweep_close_location` | 0.5 (closes in the opposite half of its range) |
| `round_step` | 0 = by price: ₹5 under ₹100, ₹10 under ₹500, ₹50 under ₹1,000, ₹100 under ₹5,000, ₹500 under ₹20,000, ₹1,000 above |
| `round_count` | 3 levels above and below the last price |

Round numbers are display only: price crosses them all the time, so they aren't used for sweep detection. A CHoCH "sweep" (video 9: a CHoCH that closes back inside within 3 candles) and a liquidity sweep (a single candle that wicks through a pool and closes back) are related but separate labels.

### BOS quality, retest entry and higher-timeframe alignment (video 10)

- **Strong vs weak BOS**: three checks. Break candle and volume use the same settings as the CHoCH checks below (`min_body_pct` 0.6, `beyond_ratio` 0.25, `volume_ratio` 1.2, `lookback` 10). The new settings are:

| Check / setting | Default | Meaning |
| --- | --- | --- |
| Clean pullback: `clean_efficiency` | 0.5 | The pullback leg (from the broken swing to the pullback low) must be orderly: net move / total close-to-close travel at least 0.5 (1 = a straight line, low = choppy) |
| Clean pullback: `max_linger` | 5 | ...and at most 5 candles spent after the pullback low before the break (no long grind at support) |
| `strong_score` | 2 | Checks (of 3) needed for strong |

  The video also mentions pulling back to a "logical level" (order block, FVG, prior swing low). That part waits until order blocks and FVGs are built.
- **Retest entry status** (bullish BOS; bearish is the mirror): after moving away, price comes back to within `retest_tolerance` of the broken level and closes above it, so **retest held**. A close back below the level first means **failed** (the BOS failed). If the next BOS comes first, the status is **ran without a retest**; otherwise it is **awaiting retest**. A weak BOS that is still awaiting shows "wait for a retest", per the video.
- **Higher-timeframe alignment**: every BOS and CHoCH is flagged *with HTF*, *against HTF* or *HTF ranging*, using the structure (same rules) on the next timeframe up: 5m/15m to 1h, 1h to 1d, 1d to weekly (built from daily candles). Only HTF candles that had closed by the event count, so there's no look-ahead. You can choose the HTF or switch it off in the UI. 4H isn't used yet (NSE 4H definition still open). On simulated data each interval is generated separately, so the alignment there is only a demo.

### CHoCH quality and confirmation (video 9)

- **Pullback vs CHoCH**: a candle that reaches the last HL (uptrend) or LH (downtrend), within `retest_tolerance` average ranges, but closes on the trend side is a *normal pullback*: structure intact, shown as "PB held" (switch on "Pullbacks that held"). Only a close through the level is a CHoCH.
- **Strong vs weak**: each CHoCH gets four checks. The video gives no numbers, so these are adjustable starting points:

| Check | Passes when (default) |
| --- | --- |
| Break candle | Body at least 60% of its range (`min_body_pct` 0.6) and the close is at least 0.25 average ranges beyond the level (`beyond_ratio`), average over the last 10 candles (`lookback`) |
| Volume | Break candle volume at least 1.2x the 10-candle average (`volume_ratio`) |
| Trend maturity | The trend being broken had at least 2 BOS (`mature_bos`) |
| Held beyond | No close back inside the level within 3 candles (`snapback_candles`) |

  Rating: **sweep** if price closed back inside within the window (the video's clearest tell of a liquidity sweep), **pending** until the window has passed, otherwise **strong** with at least 3 of 4 checks (`strong_score`) and **weak** below that.
- **Two-step confirmation** (for a bearish CHoCH; a bullish one is the mirror): (1) a new swing high forms below the swing high before the break (a lower high), and (2) a retest: after moving away, price comes back to within `retest_tolerance` of the broken level and does not close back above it. Status: awaiting, new swing formed, retest held, confirmed, or failed (a close back above the level at any point before confirmation). The chart marks Retest, Confirmed and Reclaimed.
- The confirmation is shown as status only. The trend flips on `choch_to_reverse` CHoCHs in a row that each held for `snapback_candles` (video 7). Sweeps don't count.
- Strength and confirmation look at candles after the break, so the latest CHoCH updates as new candles close. Detection of the CHoCH itself never looks ahead.

### Swing significance (video 8)

| Level | Candles held each side (default) | Use |
| --- | --- | --- |
| Minor | 1 to 2 | Internal structure and entry timing; too noisy for Daily direction |
| Intermediate | 3 to 4 (`intermediate_min_candles` = 3) | Core 4H/Daily structure: HH/HL, BOS, CHoCH |
| Major | 5 or more (`major_min_candles` = 5) | Highest-timeframe anchors |

The video's ranges overlap at 3 and 5 ("3 or fewer", "3 to 5", "5+"), so the cut-offs are settings. "Candles held" (`strength`) counts candles on each side until one goes beyond the swing, so it can keep growing as new candles close.

- **Weight**: each swing reports candles held each side, the size of the move into it (from the opposite extreme since the previous opposite swing, in price and %), and how far it cleared the previous swing of the same kind.
- **Chart**: minor swings show in lower case (`hh`), intermediate as `HH`, major as `HH★`, and the dot grows with the level. A filter hides lower levels (All / Intermediate+ / Major).
- **Too many swings**: on Daily, if more than 6 swing points are on screen, the chart suggests showing fewer levels, raising the swing size, or zooming in.
- **Spacing**: the gaps between the last three swing highs and between the last three swing lows are compared. Widening means momentum is building; shrinking (each new high barely clears the last) means the side in control is tiring.

External vs internal: two runs of the same engine, external with `swing_length` (by timeframe) and internal with `internal_swing_length` (1). The "Realign" marker shows the video's entry condition: the first internal CHoCH back in the direction of the external trend (for example, internal structure closing above its own lower high during a pullback in an external uptrend). For now both layers run on the same timeframe. The multi-timeframe version (Daily external, 4H internal) waits for a decision on how to build 4H candles from the NSE session (9:15 to 15:30 IST).

### Why Lightweight Charts and not a TradingView widget

TradingView's embeddable widgets are iframes that load TradingView's own data and can't take custom markings. Lightweight Charts is TradingView's open-source (Apache 2.0) library: it looks the same, takes our candles, and lets us draw our own markers and lines. The license asks for attribution, which the small TradingView logo on the chart provides. Times on the chart are shown in IST.

## Execution: order book, order types, slippage (video 27)

Code: `app/execution/` (orderbook.py, advisor.py), `/api/execution/*`, Orders tab → Execution check.

The chart shows the last traded price; a market order pays whatever rests on the other side. **Candles carry no depth**, so depth is a pluggable feed (`DepthProvider`): `NoDepth` (default, nothing assumed), `SimulatedDepth` (demo ladder around the last price, NSE tick ₹0.05, about 0.02% spread, wider and thinner when the period is thin), and later Kite's 5-level market depth.

- **Slippage walk**: a market order eats levels one by one; average price and slippage per share, total and in R of the plan. The video's case (2 at 64,001 / 64,005 / 64,010 against a chart price of 64,000) gives 64,005.75.
- **Order type advice**: LIMIT when there is a planned entry at a key level, no depth feed, a spread wider than `max_spread_pct` (0.10%), a thin period, or a book too shallow for the size; otherwise MARKET is cheap.
- **Stop realism**: a stop is a pending market order. SL-M fills past its trigger (`stop_slippage_pct` 0.10% expected, `gap_slippage_pct` 2% on a gap / event day), shown in R; SL (stop-limit) caps the price but may not fill in a gap. Shares for 1R on the trigger vs on the expected fill.
- **Stop clusters**: untaken liquidity pools (video 11) become sell-stop zones below lows and buy-stop zones above highs, `cluster_band_pct` (0.3%) wide. A stop inside one fails check 4.
- **Thin periods (IST)**: pre-open 9:00–9:15, first `open_avoid_minutes` (15) after 9:15, last `close_avoid_minutes` (15) before 15:30, closed hours, and `event_dates` (results, RBI, Budget).
- **The 5 practical changes** are a checklist: spread first, limit for planned entries, clusters mapped, stop beyond the crowd, thin / news periods.
- **Risk gate**: `spread_rule` (on) refuses a MARKET buy over the spread limit, only when a depth feed is set for the gate (none by default). `thin_market_rule` (off = advise only) refuses MARKET buys in thin periods. `size_for_slippage` (off) checks 1R against the stop's expected fill instead of the trigger. Limit orders are never refused on these grounds.
- **Example** (the video's Bitcoin trades shown on an NSE stock, Daily, same R; both are on the panel): beginner market ₹1,350 / stop ₹1,340 inside the cluster → stopped (1R would need 1,000 shares; the 50% cap allows 370, so he loses ₹3,700); aware limit ₹1,360 / stop ₹1,290 below demand and the sweep / target ₹1,570 → +3R with 142 shares (₹29,820). Slippage: the video's 2 BTC at 64,001 / 64,005 / 64,010 = 64,005.75, and on NSE 2,000 shares at ₹1,500.05 / 1,500.25 / 1,500.50 = ₹1,500.29 average (₹575 over the chart price).

## Liquidity sweep vs real breakout (video 28)

Code: `app/analysis/breaks.py`, `breaks` in `/api/analysis`, Chart analysis → "Sweep or real breakout?", chart layer "Key-level breaks".

Every taken liquidity pool (swing high / low, equal highs / lows from video 11) is a break, judged on the main timeframe (Daily / 4H for swing; the video says 15m or higher) with five signs. Each leans rejection (sweep), acceptance (breakout), neutral or pending:

| Sign | Sweep (rejection) | Breakout (acceptance) |
| --- | --- | --- |
| 1. Close | closed back inside | body ≥ `close_body_pct` (50%) closed ≥ `close_beyond_pct` (0.1%) beyond |
| 2. Follow-through (`follow_candles` 3) | closed back inside | every close beyond (retest within `retest_tolerance_pct` 0.2% that holds is noted) |
| 3. Displacement & volume (`displacement_window` 3) | candle ≥ `displacement_ranges` (1.5) avg ranges against the break, or absorption (volume ≥ 1.5x, body < 30%) | the same with the break, FVG / volume ≥ 1.2x noted |
| 4. Context | against HTF trend, beyond `deep_premium_pct` (75%) of the impulse range, equal highs / lows (bait) | with HTF trend, launched from discount (lowest low of the last 10 candles) |
| 5. Timing | first `open_minutes` (15) after 9:15 (1H and below), gap through the level at the open, news-style spike (≥ 2.5 avg ranges on 2x volume) | steady progress into the level (3 rising closes) |

Verdict: ≥ `majority` (3) one way with ≤ `max_opposing` (1) the other; else mixed (pass); "developing" until the follow-through window has closed. Setups (never on the break candle): sweep → CHoCH the other way within 10 candles, entry on the pullback into the FVG, stop beyond the sweep extreme + `stop_buffer_pct` (0.1%), target the nearest untaken pool; breakout → retest within 10 candles that closes back beyond with a rejection close, entry at that close, stop below the retest low − buffer, target the next pool beyond. `min_rr` 2.5 (the video's trades are 2.8 and 3.8). Cash delivery can't short: bearish setups are shown as "don't buy / take profits".

Confluence: a sweep verdict counts in the Liquidity framework (not a new factor); a sweep that was really accepted no longer counts; reducers for a mixed break and for fading a real break. Risk gate (`break_rule`, on): a plan can carry `break_side` / `break_verdict`; refused when mixed or developing, buying a swept high, or buying into a real breakdown. Key levels from sessions (PDH / PDL, opening range) are not breaks yet; swing users get pools only.

Examples: the video's two gold 15m trades are shown as told, then on an NSE stock (₹1,500, Daily, delivery) with the same R: sweep of equal lows at ₹1,500 after a results gap → buy the FVG ₹1,508, stop ₹1,468, target ₹1,620 = 2.8R; breakout of ₹1,500 → retest buy ₹1,508, stop ₹1,468, target ₹1,660 = 3.8R; 250 shares (₹3.8 lakh) for 1R. Buying the ₹1,548 breakout close instead = 1.4R.

## Power of 3 / AMD (video 29)

Code: `app/analysis/power_of_three.py`, `amd` in `/api/analysis`, Chart analysis → "Power of 3 (AMD)", chart layer "Power of 3".

The video reads accumulation → manipulation → distribution inside a gold day (Asian range, London sweep, New York run). NSE has no such sessions and the user swing trades, so the AMD candle is the parent candle of the chart: **the week** on Daily and 4H charts (accumulation = the first `accum_candles`: 2 days on Daily, 3 bars on 4H), **the day** on 1H and below (intraday, secondary: the first 2 hourly bars of the NSE session).

- **Bias first**: higher-timeframe trend, premium / discount of the open in the impulse range, and the side of the nearest untaken pool; `bias_votes` (2) must agree. No bias = no trade (AMD says a fake move comes first, not the direction).
- **Open rule**: the week / day open is drawn as a line; with a bullish bias the best buys are below it.
- **Phases**: accumulation range ("tight" within `accum_max_ranges` 2.5 avg candle ranges) → manipulation = first trade beyond the range against the bias, confirmed by a close back inside within `follow_candles` (3); held beyond for 3 = invalidated (it was the real move) → distribution = internal CHoCH / BOS and an FVG in the bias direction within `confirm_window` (6).
- **Setup**: entry on the pullback into the FVG within `entry_window` (6), stop beyond the manipulation extreme + `stop_buffer_pct` (0.1%), target the previous week's (day's) high / low, else the nearest untaken pool; `min_rr` 3. A breakout of the range without manipulation is not chased.
- **Candle read**: each completed week / day: bullish = open → low (wick, trap) → high → close near the high (`wick_min_pct` 20%, `close_zone_pct` 30%).
- **Confluence**: no new factor (sweep and FVG already count); reducer for buying inside the accumulation range before any manipulation; note for entries above / below the period open.
- **Risk gate** (`amd_rule`, on): with `period_open` on the plan, a buy above it is refused; with `manipulation_low`, the stop must be below it.
- **Example**: the video's gold day (open 4,120, range 4,112–4,126, sweep 4,104, entry 4,117, stop 4,101, target 4,170 = 3.3R) next to an NSE stock's week on Daily candles with the same R: open ₹1,500, Mon–Tue range ₹1,480–1,515, Wednesday dip to ₹1,460, FVG entry ₹1,492.50, stop ₹1,452.50, target last week's high ₹1,625 = 3.3R, 250 shares (₹3.7 lakh).

## Optimal Trade Entry (video 30)

Code: `app/analysis/ote.py`, `ote` in `/api/analysis`, Chart analysis → "Optimal Trade Entry (OTE)", chart layer "OTE".

- **Qualifying leg only**: a liquidity sweep at the origin, displacement (leg ≥ `displacement_ranges` 2 avg candle ranges and one candle body ≥ `body_ratio` 1 avg range) and a BOS / CHoCH in the same direction within `leg_max_candles` (10). All three, or no fib.
- **Wick to wick**: from the sweep extreme to the leg's extreme (confirmed after `end_confirm` 2 candles without a new one). Levels 50 / 62 / **70.5** / 79 % (`zone_low_pct`, `sweet_spot_pct`, `zone_high_pct`).
- **Bias filter** (`bias_filter` on): a leg against the higher-timeframe trend is drawn but not traded.
- **Confluence in the zone** (each once, the zone itself not counted): FVG from the leg, valid order block, right side of the week / day open (video 29). Session timing is n/a on NSE swing charts. `min_factors` 2 = high probability, else "thin". In the confluence scorer OTE is a note only (no double counting).
- **Entry** (`entry_confirm`): 0 = limit at 70.5% (default), 1 = first internal CHoCH / BOS after price enters the zone (stands in for the 4H confirmation on Daily). Must come within `entry_window` (15) candles.
- **Stop** beyond the origin + `stop_buffer_pct` (0.1%), never at 79%. **T1** = the leg's extreme: close `partial_pct` (50%) and move the stop to breakeven (video 21). **Final** = next untaken liquidity pool beyond the leg; R for both, `min_rr` 2 on the final.
- **Ignored**: a reversal from a pullback of `shallow_pct` (50%) or less that makes a new extreme (no chase); trading through the origin before the entry invalidates the leg.
- **Risk gate** (`ote_rule`, on): with `ote_origin` / `ote_extreme` on the plan, a buy above the 62% level (`ote_zone_low_pct`) is refused, and the stop must be below the origin. Plans can also record `entry_method` (limit / confirm).
- **Example**: the video's gold leg 4,104 → 4,140 (62% 4,118, 70.5% 4,115, 79% 4,112; entry 4,115, stop 4,101, T1 4,140 ≈ 1.8R, final 4,170 ≈ 3.9R) next to an NSE stock on Daily candles with the same R: leg ₹1,460 → ₹1,550, 70.5% ₹1,486.55, buy limit ₹1,487.50, stop ₹1,452.50, T1 ₹1,550 = 1.79R (half off, stop to breakeven), final last week's high ₹1,625 = 3.93R, 285 shares (₹4.2 lakh), whole trade +2.86R. A stop at 79% (₹1,478.90) would sit only ₹8.60 under the entry.

## The 7-stage entry model (video 31)

Code: `app/analysis/seven_stage.py`, `seven_stage` in `/api/analysis`, `POST /api/analysis/seven-stage/backtest`, `GET /api/broker/model-status`, Chart analysis → "7-stage entry model".

Every liquidity sweep is checked stage by stage; the first failure stops the evaluation and names the blocker ("sit on your hands"):

1. **Bias**: higher-timeframe structure, premium / discount of the last close and an untouched draw on liquidity beyond price must all agree (`bias_votes` 3).
2. **Levels**: previous period high / low, period open, accumulation range, the swept level, the nearest FVG; at least `min_levels` (2), at most `max_levels` (6).
3. **Time**: London / New York don't exist on NSE. On 4H / Daily it passes (event days are refused by the gate's execution settings, video 27); on 1H and below the trigger avoids the first / last `edge_minutes` (15).
4. **Trap**: the sweep is against the bias and closed back inside (not broken through).
5. **Confirmation**: the video 30 qualifying leg (displacement + CHoCH / BOS) plus an FVG inside the leg.
6. **Entry**: the OTE has an FVG or OB inside it, sits on the right side of the period open (`require_open_side`) and price filled there (no chase).
7. **Risk**: stop beyond the sweep, T1 at the leg extreme (half + breakeven), final at the liquidity; at least `min_rr` (2).

- **Risk gate** (`seven_stage_rule`): a plan with `entry_model` "seven_stage" needs `stages_passed` 7 and its `rules_version`; the stage record is shown on the journal row.
- **Frozen rules** (`freeze_trades` 50): the first 7-stage trade freezes the rules version (a hash of every stage and OTE setting); a plan with a changed version is refused until 50 trades have run on the frozen one.
- **Live rollout** (`live_rollout`): 7-stage trades risk `rollout_risk_pct` (0.5%) until `rollout_min_trades` (20) live trades reach `rollout_match_pct` (80%) of `backtest_expectancy_r`. No demo step: trades go live on Kite later.
- **Backtest scan**: the first `backtest_setups` (50) setups passing all 7 stages across the watchlist, in time order, with win rate, expectancy, total and max drawdown in R. Simulated data gives few: the stages are strict by design.
- **Example**: the video's gold sell (sweep 4,124, sell 4,117, stop 4,127, T1 4,100 = 1.7R, final 4,070 = 4.7R) mirrored as an NSE long on Daily (₹ = 1,500 + (4,110 − gold) × 4): sweep ₹1,444, buy ₹1,472, stop ₹1,432, T1 ₹1,540 = 1.7R, final ₹1,660 = 4.7R, 250 shares (₹3.7 lakh).

## Open design questions (for later)

- Data source and storage (broker feed vs. vendor, tick vs. bar, database for history)
- Event-driven live engine vs. scheduled runs
- Multi-symbol portfolio backtests, shorting, intraday square-off
- Risk limits (max loss per day, exposure caps) and order management
- Persistence for orders, plans and the journal (currently in memory, lost on restart)
- Kite adapter behind the Broker interface (the risk gate wraps it unchanged)
- Multi-timeframe structure: NSE 4H is defined as two session blocks (9:15–13:15, 13:15–15:30) for now; awaiting confirmation. Which timeframe feeds the internal layer

## Simulated data notes

Prices are a deterministic mean-reverting random walk per symbol and interval, stable within a day. Intraday bars follow NSE hours (weekdays 9:15 to 15:30 IST; holidays are not modelled) with a U-shaped volume and volatility profile. Intraday and daily series are generated independently, so they don't line up with each other.
