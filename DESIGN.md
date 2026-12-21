# UI Design System — Sutra

Read this before creating or editing any UI. It is the source of truth for the frontend in `frontend/`.

## Aesthetic Direction
Institutional trading terminal inspired by Linear, Koyfin, and Bloomberg Next.
Dense, calm, high-contrast, data-first. Zero decorative fluff.

The app exists so Piyush does not have to watch it: the scanner finds setups and gives the call, he places the trade by hand on Zerodha Kite, and everything after entry is managed from the chart and shown as calls. When he does open it, the screen answers three questions in order: what do my open positions need and what is ready (left rail), what does the chart say (center), and may I trade it (right panel and its gate verdict). There is no teaching material, demo trading or order entry in the app.

Signature element: the **gate verdict bar** at the foot of the right panel. One solid line that is either green (`Gate clear`) or red (`Blocked: <the exact rule>`). Everything else stays quiet so this reads first.

## Brand
The app is **Sutra** (a thread; also a short rule). The mark is one thread that enters from the left edge of a 7/32-radius tile, turns into an S and ends in a knot in the CTA blue: the call at the end of the analysis. Tile = text-primary colour (`#0F172A` / `#F1F5F9`), thread = panel colour, so it inverts with the theme (`frontend/src/brand/SutraMark.tsx`). It sits at the far left of the top bar with the word "Sutra" (IBM Plex Sans 600, 15px). Favicon `public/sutra.svg`; Home Screen / PWA icons in `public/icons/` are the same mark. Start-up loader (inline in `index.html`, so it shows before the JS loads): the thread draws itself from the tail to the knot, then the knot lands, on a 1.4s loop; static under reduced motion; held at least 0.7s so it never flashes. The same animation, from the theme tokens, is the only in-app loader (`SutraLoader` in `brand/SutraMark.tsx`): the scanner, the chart and the call panel show it while their data loads, with no "Loading" text.

## Hard Bans (Never Use)
- No purple/indigo/cyan "AI" gradients or glowing drop shadows
- No glassmorphism / backdrop-blur cards
- No marketing hero banners or fake summary KPI widgets
- No rounded-2xl / rounded-3xl bubbles (use 4px–6px radius max)
- No bounce, scale-on-hover, or spring animations
- No pure #000000 black or pure #FFFFFF text
- No Recharts (or any SVG chart library) for price data: every price or equity chart is Lightweight Charts

## Color Tokens (two themes)
Defined once as CSS variables in `frontend/src/styles.css` and exposed to Tailwind (`bg-canvas`, `bg-panel`, `bg-elevated`, `text-fg`, `text-fg-2`, `text-fg-3`, `text-bull`, `bg-bull-tint`, ...). Use the token, never a raw hex, in components. **Light is the default**; dark is the alternative, switched with the Light / Dark button in the top bar and kept in the browser (`localStorage.theme`, applied in `index.html` before first paint). Tailwind's `dark:` variant follows `[data-theme="dark"]`, not the OS setting.

| Token | Light (default) | Dark | Use |
| --- | --- | --- | --- |
| Canvas | `#F8FAFC` | `#0B0E14` | root canvas, chart area |
| Panel | `#FFFFFF` | `#131722` | rails, panels, top bar, cards |
| Elevated | `#F1F5F9` | `#1E222D` | hover rows, popovers, inputs, segmented controls |
| Hairline | `#E2E8F0` | `#2A2E39` | every separator, table borders, inputs (strong: `#CBD5E1` / `#363A45`) |
| Text primary | `#0F172A` | `#F1F5F9` | tickers, prices, values, headings |
| Text secondary | `#475569` | `#94A3B8` | labels, column headers, timestamps |
| Text muted | `#64748B` | `#828CA0` | hints, disabled, axis text |
| Brand / CTA | `#2563EB` | `#3B82F6` | active tab, focus ring, selection, chart portfolio line; buttons fill `#2563EB` in both themes so white text keeps 5.2:1 |
| CTA tint | `#EFF6FF` | `#172645` | selected rows, active toggles |
| Bullish text / mark | `#047857` / `#059669` | `#10B981` | + P&L, passed checks, gate clear / up candles, bars, dots |
| Bullish tint | `#ECFDF5` | `#0D302D` | positive badges, market open |
| Bearish text / mark | `#DC2626` | `#F87171` / `#EF4444` | − P&L, failed checks, gate blocked, exit calls / down candles |
| Bearish tint | `#FEF2F2` | `#441A20` | negative badges, market closed, blocked bar |
| Warning text / mark | `#B45309` / `#D97706` | `#F59E0B` | waiting, pending, book-partial calls, Kite login |
| Warning tint | `#FFFBEB` | `#3A2A1A` | warning badges, pre-open |

Palette chosen by Piyush (2026-12-20). The light "mark" colours (`#059669`, `#D97706`) are too light for small text on white, so text uses one step darker; marks (candles, bars, dots, lines) use the palette value. Dark tints are the palette's deep green / red / amber (`#064E3B`, `#7F1D1D`, `#78350F`) laid at 45% over the panel. Contrast on the panel, light: fg 17.9:1, secondary 7.6, muted 4.8, bull 5.5, bear 4.8, warn 5.0, CTA 5.2. Dark: fg 16.3, secondary 7.0, muted 5.3, bull 7.1, bear 6.4 (5.4 on its tint), warn 8.3, CTA 4.9. Neither theme uses pure `#000000`; white is a surface colour only, never text on white.

Chart colours are read from the same tokens (`components/chartTheme.ts`, `chartColors()`), and the chart is rebuilt when the theme changes; zone fills use the tint values. The gate verdict bar uses the bull / bear tint with the solid signal colour for its text in both themes.

## Texture & Depth
- A subtle SVG fractal-noise grain overlay ONLY on the root canvas (2% dark, 2.5% light) to remove the flat plastic look.
- Separate panels with 1px hairline borders and 2–3% surface luminance steps, never heavy box shadows.

## Typography
- UI / Labels: "IBM Plex Sans" (self-hosted via `@fontsource`), 13px base, 11px uppercase labels tracked at 0.06em (`.label` utility).
- Numbers / Prices / R-multiples / Timestamps: "JetBrains Mono" (`.num` utility). `font-variant-numeric: tabular-nums` is set on `body`, so every figure in the app, prose included, has fixed width and tables align without jitter.
- Verdict and status copy names the failure, not the rule: `Blocked: stage 1 (bias) failed`, `Blocked: no written trade plan`.

## Motion
- Transitions: 150ms `cubic-bezier(0.2, 0, 0, 1)` for panel switches, hover states and drawers. Colour and opacity only; no transforms.
- Numeric updates: a 300ms background flash (green/red tint) on tick change (`.flash-up` / `.flash-down`).
- `prefers-reduced-motion` turns both off.

## Layout Architecture (Trading Cockpit)
- Compact single-row top bar (44px), with no symbol picker (stocks are picked from Opportunity / Radar / Universe and positions; the chart strip names the symbol): NSE market status badge (green `Market open`, amber `Market pre-open`, red `Market closed`, with the reason after a divider, e.g. Weekend or a holiday name; computed in the browser from the clock and the bundled NSE holiday calendar, no API calls), Daily/Weekly R-loss limit meter, the **alert bell** (unread count; a popover lists alerts newest first, each with a 3px signal-colour bar by kind: green buy zone / T1 / target, red stop, amber Kite login / data issue, blue fill; its footer sets where alerts reach you: this device's notifications and Telegram), **Kite status: `Kite live` or `Kite not connected`** (not connected links to the daily Kite login) (Kite is read-only: the app reads orders, positions, holdings and fills; it never places orders), the account value with an eye toggle (hidden by default: think in R; hidden amounts show as X's of the same width everywhere, so nothing shifts; with no value yet it reads 00,00,000.00) and an icon-only Light / Dark theme switch. Workspace tabs: Chart / Portfolio (the read-only Kite account) / Journal / **Report** / Settings. Report: six summary figures (portfolio value, unrealised and realised P&L, CAGR, alpha vs Nifty, max drawdown; "No data yet" until there is history, money placeholders 00,00,000.00), Portfolio vs Nifty 50 in Lightweight Charts with both lines rebased to 100 (portfolio in CTA blue, Nifty in muted grey, legend with live values), allocation by sector as single-hue bars, then **Cumulative R** and **Drawdown** (% below the running peak) side by side, both Lightweight Charts baseline series around 0 (bull above, bear below), then **Last 50 trades** (win rate, average win and loss in R, expectancy per trade, break-even win rate, sample size; when expectancy is negative one amber line counts early exits and moved stops), **Recovery** (drawdown now and the gain to get back, worst drawdown and the gain it needed) and **Loss-streak runway** (risk per trade now, losses left today / this week against the R limits, step-away rule, account fall after 10 losses in a row, likely worst streak in 100 trades at the audit's win rate), and the call scorecard (hit / miss rate, hit-miss bar, call table with icon + label outcomes). **Settings** is a workspace tab after Journal: Appearance (theme, hide amounts), Notifications (Home Screen app, push on/off, notifications on this device, Telegram link and on/off), Alert types (entry calls, trade management, fills, Kite login reminder, evening summary; no caption under the heading), Risk (risk per trade, largest position, daily/weekly loss limits, new trades a day, break after a loss) and Kite (connection, log in). Saved on the server so every device shares them. When the API is unreachable only the Kite pill says `Backend not connected`; panels and the chart don't repeat it, and the UI never shows developer commands.
- 3-pane desktop grid (collapsible on iPad):
  1. Left rail (260px): two collapsible sections (chevron header, open/closed kept in the browser; when Scanner is closed, Open positions takes the height). **Open positions** first, one row per position with its current management call (`Hold`, `Stop moved`, `Book partial`, `Exit`, `No plan`), then the NSE scanner in three lists, each sorted by 7-stage readiness (stages passed, 0–7). **Opportunity**: trap and confirmation passed, price at or coming into the OTE entry zone. **Radar**: higher-timeframe bias clear, waiting for levels / the sweep / confirmation. **Universe**: everything watched. The square before each symbol is its Daily **market phase** (CTA blue accumulation, bull markup, warn distribution, bear markdown; half opacity = early read; name in its title / aria label), falling back to the bias colour before a phase is known. A stock in markdown, clear distribution or Weekly markdown drops to Universe with that reason; accumulation in the lowest third of its range goes on Radar. No helper sentences under the lists or at the foot of the rail.
  2. Center workspace (flex-1): full-height Lightweight Charts v5 canvas. The strip above it also shows `Phase` and the higher timeframe's phase (`1w phase` on Daily) with the same phase mark, the reason in its title. Its toolbar starts with the chart timeframe for the open stock (1W / 1D / 4H; the scanner always reads 1D), then the toggleable overlays: **Call** first, then Swings, BOS/CHoCH, Retests, OB, FVG, Breaker, P/D 50%, OTE 62–79%, IDM, Liquidity, Vol. The chart opens clean, with only Call and Vol on. Call draws the live call and nothing else (a setup that passed every step, or a ready limit buy; nothing when there is none): the swept level (amber, `Swept previous week low`), the buy zone and buy line (CTA), the stop (bear), T1, stepping stones (muted, e.g. `FVG 2,120.40`) and the final target, the only 2px line on the chart, labelled `Target 2,154.52, 2.3R` with what it is underneath (`PMH + EQH×2`). Its lines run into blank space kept right of the last candle, labels sit right-aligned there on a chip of the canvas colour and are nudged apart so close levels stay readable; target and stop also get price-axis labels. Liquidity shows only untaken external levels (previous / older day, week, month highs and lows, equal highs / lows, real swings), a few per side, plus sweeps. Two more views in the same pane: **Kite account** (positions, holdings, today's orders, trade history; a `Kite not connected` empty state until the login is wired, never made-up rows) and **Journal** (every trade booked from Kite with its R, exit, feelings and notes, tilt status on top).
  3. Right panel (320px), part of the **Chart tab only** (other tabs use the full width); shown / hidden from the button at the end of the workspace tab row: one scroll, no tabs, plain words. Top: the open position's management call when the symbol is held. Then the entry call: symbol with `Daily`, the readiness bars (steps passed of 7) and one tag (`Buy now` / `Limit buy` / `Wait` / `No trade`), one sentence saying what to do (`Place a limit buy for 120 shares at 1,486.55.`), then the **market phase**: `Phase` with how long it has held and the phase mark (square + name, `early` in muted text), its one-line reason, the Weekly phase, and `Pushing now` (Buyers in bull / Sellers in bear / Neither side, from candle body, close location and volume). Then **At the zone**: the one demand zone the call sits on (the setup's order block or FVG inside its buy zone, else a zone that just broke, else the nearest support within reach below the price), with its state on the right (`Defended` bull, `Broken` bear, `Testing` warn, `Approaching` fg, `Waiting` fg-2, text only), the zone and one plain line, then the five questions as icon + short label + answer (`Approach`, `Wick`, `Close`, `Volume`, `Higher TF`; check = helps the buy, cross = against it, dashed = no read or not there yet), and one muted line on how the zone was left (displacement size and volume, an absorption range before it). A broken zone (a close below it, not yet taken back by a close above its top) turns `Buy now` / `Limit buy` into `No trade` (`Don't buy: the zone broke.`, verdict `Blocked: Zone broken`), also when the higher timeframe is bullish, and the scanner drops it from Opportunity to Radar (backend `ZoneReadParams`). The phase mark is deliberately quieter than the call tag (no fill), the order (price now, buy price, buy zone, stop-loss, risk per share, target 1 with `sell half`, stepping stones between T1 and the final target (`Unfilled gap`, `+5.3%, trail stop`), final target with one muted line on why it was picked (previous month high, equal highs ×2, untouched 11 candles), each with its % from the buy price, Risk : Reward to T1 and to the final target, the break-even win rate for that Risk : Reward, and shares), money needed / risk in ₹ as 1R and % of account / profit at T1 and at final in ₹ and R; with no order (Wait / No trade) the setup's levels and Risk : Reward still show without shares, plus Risk : Reward from today's price, the share maths in two lines (account × risk % = risk; risk ÷ risk per share = shares; cut by the largest-position rule; why risk was lowered), **Why** (one plain line per model step that passed or failed; steps not yet checked are left out) and **Risk checks** (only the failed ones, else one `all clear` line; `All checks and steps` expands the full gate list and the raw model steps). `Buy now` = all 7 steps passed, trade still open, sized at today's price, and reward still ≥ 2x the risk from there (otherwise `No trade: don't chase`). `Limit buy` = steps 1–5 passed and the buy zone qualifies; price hasn't pulled back yet, so the order goes in at the 70.5% line. Either becomes `No trade` (`Don't buy: the Daily is in markdown.`, verdict `Blocked: Daily in markdown`) while the Daily is in markdown or clearly in distribution, or the Weekly is in markdown (backend `PhaseParams`, each switchable).
- New-trade check-in: when Kite reports a new fill, a small modal asks one feeling (calm / anxious / frustrated / excited, for before, during or after as fits) and one line of notes, saved to the journal. `Later` puts it aside for the session.
- iPad: below 1280px the right panel becomes a drawer opened from the same button at the end of the workspace tab row, and the left panel (positions + scanner) opens and closes from the button at the start of the full-width workspace tab row (on the Chart tab only; other tabs keep its empty 40px slot so the tabs never shift); it sits below that row (beside the view from 900px, sliding over it below 900px), scrolls on its own, and the choice is remembered in the browser. The tab row never moves; below 900px the scanner is always a drawer. Icons on the workspace tabs from 1100px up.
- Risk Gate states must be unmistakable: a blocked trade (stages not passed, >1% risk, >50% position cap, already holding, daily or weekly loss limit hit, tilt cooldown) shows `Don't take this trade` and lists the exact failed rule inline. When clear, the one action is `Buy N on Kite` (or `Place limit buy for N on Kite`), which opens Kite in a new tab.

## Components and libraries (locked)
| Layer | Library |
| --- | --- |
| Framework | React + Vite + TypeScript |
| Components | shadcn/ui (source in `frontend/src/components/ui`, Radix primitives) + Tailwind CSS v4. Popovers (alert bell) use `ui/popover.tsx`: panel surface, hairline border, one soft shadow (12px blur max), no zoom |
| Charts | TradingView Lightweight Charts v5; zones are `ISeriesPrimitive`s (`components/zones.ts`, `bands.ts`, `profile.ts`) |
| Tables | TanStack Table (`components/DataTable.tsx`: sorting, sticky header, dense rows) |
| Icons | Lucide React, `strokeWidth={1.5}`, 14–16px |
| Motion | CSS transitions only |

Do not add another chart, table, icon or component library without updating this file first.

## Installable app and notifications
- The UI is a PWA (`public/manifest.webmanifest`, `public/sw.js`): installable on Android / desktop, and on iPhone / iPad via Share > Add to Home Screen. The service worker only shows push notifications and opens the app on tap; it caches nothing, so prices and calls are always live.
- Settings > Notifications has one **Add to Home Screen** button on every device: where the browser offers an install prompt (Chrome / Edge / Samsung on Android and desktop) it opens it; on iPhone / iPad and other browsers it shows the steps (Share > Add to Home Screen, or the browser menu). When the app is already installed / opened from the Home Screen the row says `Installed`. iPhone / iPad only allow notifications in the Home Screen app (iOS 16.4+), so the device row says to add it first.

## Copy
- Sentence case, plain verbs. A button says what happens: `Save to journal`, not `Submit`.
- Every default is NSE cash in INR, long only (cash delivery).
- Management calls say what to do on Kite ("Move stop to …", "Book 60 shares at T1"): the app does not change orders.
