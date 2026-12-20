# UI Design System — Sutra

Read this before creating or editing any UI. It is the source of truth for the frontend in `frontend/`.

## Aesthetic Direction
Institutional trading terminal inspired by Linear, Koyfin, and Bloomberg Next.
Dense, calm, high-contrast, data-first. Zero decorative fluff.

The app exists so Piyush does not have to watch it: the scanner finds setups and gives the call, he places the trade by hand on Zerodha Kite, and everything after entry is managed from the chart and shown as calls. When he does open it, the screen answers three questions in order: what do my open positions need and what is ready (left rail), what does the chart say (center), and may I trade it (right panel and its gate verdict). There is no teaching material, demo trading or order entry in the app.

Signature element: the **gate verdict bar** at the foot of the right panel. One solid line that is either green (`Gate clear`) or red (`Blocked: <the exact rule>`). Everything else stays quiet so this reads first.

## Brand
The app is **Sutra** (a thread; also a short rule). The mark is one thread that enters from the left edge of a 7/32-radius tile, turns into an S and ends in a knot in the CTA blue: the call at the end of the analysis. Tile = text-primary colour, thread = panel colour, so it inverts with the theme (`frontend/src/brand/SutraMark.tsx`). It sits at the far left of the top bar with the word "Sutra" (IBM Plex Sans 600, 15px). Favicon `public/sutra.svg`; Home Screen / PWA icons in `public/icons/` are the same mark. Start-up loader (inline in `index.html`, so it shows before the JS loads): the thread draws itself from the tail to the knot, then the knot lands, on a 1.4s loop; static under reduced motion; held at least 0.7s so it never flashes.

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
| Canvas background | `#ECEEF2` | `#0B0D11` | root canvas only |
| Primary panel surface | `#F8F9FB` | `#12151C` | rails, panels, top bar |
| Elevated / hover | `#E4E7ED` | `#181C25` | hover rows, popovers, inputs |
| Hairline borders | `rgba(20, 27, 40, 0.10)` | `rgba(255, 255, 255, 0.07)` | every separator (1px solid) |
| Text primary | `#161A22` | `#E6E9EF` | values, headings |
| Text secondary | `#4B5366` | `#8B92A5` | labels, body copy |
| Text muted | `#626A7E` | `#6B7285` | hints, disabled, axis text |
| Bullish / Pass | `#15803D` (tint 10%) | `#16A34A` (tint 12%) | up moves, passed checks, gate clear |
| Bearish / Risk Block | `#B91C1C` (tint 9%) | `#DC2626` (tint 12%) | down moves, failed checks, gate blocked, exit calls |
| Warning / Inducement | `#B45309` (tint 10%) | `#D97706` (tint 12%) | waiting, inducement, provisional, book-partial calls |
| Neutral Accent (CTA) | `#2563EB` | `#3B82F6` | active focus and the one primary action per view, used sparingly |

Contrast (light, on the panel): text 16.5:1, secondary 7.3:1, muted 5.2:1, bull 4.8:1, bear 6.1:1, warn 4.8:1. The light signal colours are one step darker than the dark ones so they keep at least 4.5:1 on a light surface. Neither theme uses pure `#000000` or `#FFFFFF`.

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
- Compact single-row top bar (44px), with no symbol picker (stocks are picked from Opportunity / Radar / Universe and positions; the chart strip names the symbol): NSE market status badge (green `Market open`, amber `Market pre-open`, red `Market closed`, with the reason after a divider, e.g. Weekend or a holiday name; computed in the browser from the clock and the bundled NSE holiday calendar, no API calls), Daily/Weekly R-loss limit meter, the **alert bell** (unread count; a popover lists alerts newest first, each with a 3px signal-colour bar by kind: green buy zone / T1 / target, red stop, amber Kite login / data issue, blue fill; its footer sets where alerts reach you: this device's notifications and Telegram), **Kite status: `Kite live` or `Kite not connected`** (not connected links to the daily Kite login) (Kite is read-only: the app reads orders, positions, holdings and fills; it never places orders), the account value with an eye toggle (hidden by default: think in R; hidden amounts show as X's of the same width everywhere, so nothing shifts; with no value yet it reads 00,00,000.00) and an icon-only Light / Dark theme switch. Workspace tabs: Chart / Portfolio (the read-only Kite account) / Journal / **Report** / Settings. Report: six summary figures (portfolio value, unrealised and realised P&L, CAGR, alpha vs Nifty, max drawdown; "No data yet" until there is history, money placeholders 00,00,000.00), Portfolio vs Nifty 50 in Lightweight Charts with both lines rebased to 100 (portfolio in CTA blue, Nifty in muted grey, legend with live values), allocation by sector as single-hue bars, and the call scorecard (hit / miss rate, hit-miss bar, call table with icon + label outcomes). **Settings** is a workspace tab after Journal: Appearance (theme, hide amounts), Notifications (push on/off, this device, Telegram link and on/off), Alert types (entry calls, trade management, fills, Kite login reminder, evening summary; the bell always keeps every alert), Risk (risk per trade, largest position, daily/weekly loss limits, new trades a day, break after a loss) and Kite (connection, log in). Saved on the server so every device shares them. When the API is unreachable only the Kite pill says `Backend not connected`; panels and the chart don't repeat it, and the UI never shows developer commands.
- 3-pane desktop grid (collapsible on iPad):
  1. Left rail (260px): **Open positions** first, one row per position with its current management call (`Hold`, `Stop moved`, `Book partial`, `Exit`, `No plan`), then the NSE scanner in three lists, each sorted by 7-stage readiness (stages passed, 0–7). **Opportunity**: trap and confirmation passed, price at or coming into the OTE entry zone. **Radar**: higher-timeframe bias clear, waiting for levels / the sweep / confirmation. **Universe**: everything watched. No helper sentences under the lists or at the foot of the rail.
  2. Center workspace (flex-1): full-height Lightweight Charts v5 canvas. Its toolbar starts with the chart timeframe for the open stock (1W / 1D / 4H; the scanner always reads 1D), then the toggleable SMC overlays (BOS/CHoCH, OB, FVG, Breaker, P/D 50%, OTE 62–79%, Inducement, Liquidity). Two more views in the same pane: **Kite account** (positions, holdings, today's orders, trade history; a `Kite not connected` empty state until the login is wired, never made-up rows) and **Journal** (every trade booked from Kite with its R, exit, feelings and notes, tilt status on top).
  3. Right panel (320px): tabs [Call] | [7-Stage]. Call shows the open position's management call (when the symbol is held) and the entry call: entry, stop, T1, target, size, R:R, risk and capital, then the gate rules.
- New-trade check-in: when Kite reports a new fill, a small modal asks one feeling (calm / anxious / frustrated / excited, for before, during or after as fits) and one line of notes, saved to the journal. `Later` puts it aside for the session.
- iPad: below 1280px the right panel becomes a drawer opened from the top bar, and the left panel (positions + scanner) opens and closes from the button at the start of the full-width workspace tab row; it sits below that row (beside the view from 900px, sliding over it below 900px), scrolls on its own, and the choice is remembered in the browser. The tab row never moves; below 900px the scanner is always a drawer. Icons on the workspace tabs from 1100px up.
- Risk Gate states must be unmistakable: a blocked trade (stages not passed, >1% risk, >50% position cap, already holding, daily or weekly loss limit hit, tilt cooldown) shows `Don't take this trade` and lists the exact failed rule inline. When clear, the one action is `Buy N on Kite`, which opens Kite in a new tab.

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
- iPhone / iPad only allow notifications in the Home Screen app (iOS 16.4+); the bell's footer says so instead of showing a button that can't work.

## Copy
- Sentence case, plain verbs. A button says what happens: `Save to journal`, not `Submit`.
- Every default is NSE cash in INR, long only (cash delivery).
- Management calls say what to do on Kite ("Move stop to …", "Book 60 shares at T1"): the app does not change orders.
