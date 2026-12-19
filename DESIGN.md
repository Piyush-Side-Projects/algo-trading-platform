# UI Design System — Algo Trading Platform

Read this before creating or editing any UI. It is the source of truth for the frontend in `frontend/`.

## Aesthetic Direction
Institutional trading terminal inspired by Linear, Koyfin, and Bloomberg Next.
Dense, calm, high-contrast, data-first. Zero decorative fluff.

The app exists so Piyush does not have to watch it: the scanner finds setups and sends a call. When he does open it, the screen answers three questions in order: what is ready (left rail), what does the chart say (center), and may I trade it (right panel and its gate verdict).

Signature element: the **gate verdict bar** at the foot of the right panel. One solid line that is either green (`Gate clear`) or red (`Blocked: <the exact rule>`). Everything else stays quiet so this reads first.

## Hard Bans (Never Use)
- No purple/indigo/cyan "AI" gradients or glowing drop shadows
- No glassmorphism / backdrop-blur cards
- No marketing hero banners or fake summary KPI widgets
- No rounded-2xl / rounded-3xl bubbles (use 4px–6px radius max)
- No bounce, scale-on-hover, or spring animations
- No pure #000000 black or pure #FFFFFF text
- No Recharts (or any SVG chart library) for price data: every price or equity chart is Lightweight Charts

## Color Tokens (Dark Desk Theme)
Defined once as CSS variables in `frontend/src/styles.css` and exposed to Tailwind (`bg-canvas`, `bg-panel`, `bg-elevated`, `text-fg`, `text-fg-2`, `text-fg-3`, `text-bull`, `bg-bull-tint`, ...). Use the token, never a raw hex, in components.

| Token | Value | Use |
| --- | --- | --- |
| Canvas background | `#0B0D11` | root canvas only |
| Primary panel surface | `#12151C` | rails, panels, top bar |
| Elevated / hover | `#181C25` | hover rows, popovers, inputs |
| Hairline borders | `rgba(255, 255, 255, 0.07)` (1px solid) | every separator |
| Text primary | `#E6E9EF` | values, headings |
| Text secondary | `#8B92A5` | labels, body copy |
| Text muted | `#5A6173` | hints, disabled, axis text |
| Bullish / Pass | `#16A34A` (tint `rgba(22, 163, 74, 0.12)`) | up moves, passed checks, gate clear |
| Bearish / Risk Block | `#DC2626` (tint `rgba(220, 38, 38, 0.12)`) | down moves, failed checks, gate blocked |
| Warning / Inducement | `#D97706` (tint `rgba(217, 119, 6, 0.12)`) | waiting, inducement, provisional |
| Neutral Accent (CTA) | `#3B82F6` | active focus and the one primary action per view, used sparingly |

Chart overlays reuse the same three signal colours plus the accent; zone fills use the tint values.

## Texture & Depth
- A subtle 2% opacity SVG fractal-noise grain overlay ONLY on the root canvas (`#0B0D11`) to remove the flat plastic dark-mode look.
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
- Compact single-row top bar (44px): symbol selector, HTF/MTF/LTF timeframe switcher (swing default Weekly / Daily / 4H), Daily/Weekly R-loss limit meter, **Kite status: `Kite live` or `Kite not connected`** (there is no paper mode: real trades go through Kite once the adapter is wired), and the ₹ P&L visibility toggle (hidden by default, video 22).
- 3-pane desktop grid (collapsible on iPad):
  1. Left rail (260px): NSE scanner in three lists, each sorted by 7-stage readiness (stages passed, 0–7). **Opportunity**: trap and confirmation passed, price at or coming into the OTE entry zone. **Radar**: higher-timeframe bias clear, waiting for levels / the sweep / confirmation. **Universe**: everything watched. These lists are what will trigger calls.
  2. Center workspace (flex-1): full-height Lightweight Charts v5 canvas with toggleable SMC overlays (BOS/CHoCH, OB, FVG, Breaker, P/D 50%, OTE 62–79%, Inducement, Liquidity). The deeper tools (chart lab with every parameter, multi-timeframe, backtest, risk, trade management, psychology, orders) open as workspace views in the same pane.
  3. Right panel (320px): tabs for [7-Stage] | [Risk Gate & Plan] | [Tilt & Journal].
- iPad: below 1280px the right panel becomes a drawer opened from the top bar, and the scanner stays docked only beside the chart (the deeper tools get the full width); below 900px the scanner is always a drawer. Short workspace labels (MTF, Manage) below 1100px.
- Risk Gate states must be unmistakable: a blocked trade (missing plan, >1% risk, >50% position cap, daily or weekly loss limit hit, tilt cooldown) disables execution and lists the exact failed rule inline.

## Components and libraries (locked)
| Layer | Library |
| --- | --- |
| Framework | React + Vite + TypeScript |
| Components | shadcn/ui (source in `frontend/src/components/ui`, Radix primitives) + Tailwind CSS v4 |
| Charts | TradingView Lightweight Charts v5; zones are `ISeriesPrimitive`s (`components/zones.ts`, `bands.ts`, `profile.ts`) |
| Tables | TanStack Table (`components/DataTable.tsx`: sorting, sticky header, dense rows) |
| Icons | Lucide React, `strokeWidth={1.5}`, 14–16px |
| Motion | CSS transitions only |

Do not add another chart, table, icon or component library without updating this file first.

## Copy
- Sentence case, plain verbs. A button says what happens: `Open order ticket`, not `Submit`.
- Every example and default is NSE cash in INR (the source videos use crypto, forex and gold; adapt them).
- Analysis panels say "analysis only, no orders" where nothing is sent to a broker.
