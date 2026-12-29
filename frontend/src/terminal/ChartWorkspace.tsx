// Center workspace: full-height Lightweight Charts canvas with today's live candle the lines of the call and the indicators the live rules read.
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import PriceChart, { withToday, type Shown } from "../components/PriceChart";
import { LEAD_VOLUME, shortVolume, strength, usualVolume } from "../components/indicators";
import { useTheme } from "../theme";
import { cn } from "@/lib/utils";
import type { Candle, Trend } from "../types";
import { TIMEFRAMES, useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { PhaseMark } from "./bits";
import { heldCall, planCall } from "./chartCall";
import { TAG_TONE, readCall } from "./call";
import { planFor } from "./plan";
import { NEED, needOf, sayOf } from "./multibagger";

// What a rule reads today, and premium / discount, which he asked for as a guide. `on`: where it exists. The call's lines, volume, averages and the 1-year high start on.
type Key = "call" | "fair" | "volume" | "average50" | "average40w" | "high" | "nifty";
const INDICATORS: { key: Key; label: string; title: string; on: string[]; swatch?: string }[] = [
  { key: "call", label: "Call", title: "Price lines of the call: the buy or bought price, stop-loss and target, or the price to get back over", on: ["1w", "1d", "4h"] },
  { key: "volume", label: "Volume", title: "Full colour = at least 1.5x the usual volume. The line is the average of the 20 candles before", on: ["1w", "1d", "4h"] },
  { key: "fair", label: "Premium / discount", title: "The 1-year range. Above its middle (the fair price, Fibonacci 50%) the stock is at a premium, under it at a discount. A guide, not a buy rule", on: ["1w", "1d", "4h"] },
  { key: "average50", label: "50-day average", title: "Up to 5% over it is a good price for a strong stock. An older breakout trade is sold under it when it is also weaker than the Nifty 50 and its sector", on: ["1d"], swatch: "var(--series-7)" },
  { key: "high", label: "1-year high", title: "The highest price of the year before. A buy has to be within 10% of it", on: ["1d"], swatch: "var(--warn-mark)" },
  { key: "nifty", label: "vs Nifty 50", title: "The strip under the chart: what the stock made in the 3 months before each date, less what the Nifty 50 made. Green over the line = it did better", on: ["1w", "1d", "4h"] },
  { key: "average40w", label: "40-week average", title: "A Multibagger stock is sold after two weekly closes under it", on: ["1w"], swatch: "var(--series-7)" },
];
const SAVED = "chartIndicators"; // the ones switched off, kept in this browser
function savedOff(): Key[] {
  try { const v = JSON.parse(localStorage.getItem(SAVED) ?? "null"); return Array.isArray(v) ? v : ["nifty"]; } catch { return ["nifty"]; }
}

const NONE: Candle[] = [];
const clock = (ms: number) => new Date(ms).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
const trendTone = (t: Trend | null | undefined) => (t === "bullish" ? "text-bull" : t === "bearish" ? "text-bear" : "text-fg-2");

export default function ChartWorkspace() {
  const { analysis, analysisError, analysisLoading, symbol, interval, setInterval, offline, scanning, live, liveAt, liveFailed, liveCandles, selectedRow: row, calls, buys, multibagger } = useDesk();
  const q = live[symbol];
  const [theme] = useTheme();
  const [hover, setHover] = useState<number | null>(null);
  const [pinned, setPinned] = useState<number | null>(null);
  const [off, setOff] = useState<Key[]>(savedOff);
  const has = (k: Key) => !off.includes(k) && INDICATORS.find((x) => x.key === k)!.on.includes(interval);
  const toggle = (k: Key) => { const next = off.includes(k) ? off.filter((x) => x !== k) : [...off, k]; localStorage.setItem(SAVED, JSON.stringify(next)); setOff(next); };
  const [nifty, setNifty] = useState<Candle[] | null>(null);
  const wantNifty = has("nifty");
  useEffect(() => {
    if (!wantNifty || nifty) return;
    let on = true;
    api.history("NIFTY50", "1d", 1000).then((c) => { if (on) setNifty(c); }).catch(() => {});
    return () => { on = false; };
  }, [wantNifty, nifty, symbol]);
  // Daily closes of the open stock, further back than the chart, so the comparison reads the same on every timeframe.
  const [daily, setDaily] = useState<{ symbol: string; candles: Candle[] } | null>(null);
  useEffect(() => {
    if (!wantNifty || !symbol) return;
    let on = true;
    api.history(symbol, "1d", 1000).then((candles) => { if (on) setDaily({ symbol, candles }); }).catch(() => {});
    return () => { on = false; };
  }, [wantNifty, symbol]);
  // The strip only describes the open stock: while another stock's chart is still drawn (faded, loading), it stays empty.
  const data = analysis && analysis.symbol === symbol ? analysis : null;
  const range = has("fair") ? row?.reading?.range ?? null : null;
  const volumeOn = has("volume"), highOn = has("high"), averageOf = has("average50") ? 50 : has("average40w") ? 40 : null;
  const against = useMemo(() => (wantNifty && data && nifty && daily?.symbol === symbol ? strength(data.candles, daily.candles, nifty) : null), [wantNifty, data, nifty, daily, symbol]);
  const points = useMemo(() => against && data!.candles.flatMap((k, n) => (against[n] === null ? [] : [{ ts: k.ts, value: against[n]! }])), [against]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = useMemo<Shown>(() => ({ volume: volumeOn, high: highOn, average: averageOf, strength: points, range: data ? range : null }), [volumeOn, highOn, averageOf, points, data, range]);
  const today = data && data.interval === interval ? liveCandles : NONE;
  const candles = useMemo(() => (data ? withToday(data.candles, today) : []), [data, today]);
  const i = hover ?? pinned ?? candles.length - 1;
  const c = candles[i] ?? null;
  const prev = candles[i - 1] ?? null;
  const usual = useMemo(() => usualVolume(candles), [candles]);
  const now = !!c && today.length > 0 && i === candles.length - 1; // the candle still moving: its close is the last price
  // The live figure is the change since yesterday's close on every timeframe, like the lists; another candle's is since the one before it.
  const chg = now && q?.change_pct != null ? q.change_pct : c && prev ? ((c.close - prev.close) / prev.close) * 100 : null;
  const fmt = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  // The call is read on the Daily and drawn on whichever timeframe is open. Memoised on its parts, not the row: the
  // row is rebuilt with every live price.
  const pos = calls.find((x) => x.symbol === symbol);
  const said = row && !pos ? readCall(row, buys) : null, order = said?.order ?? null, listed = row?.list === "opportunity";
  const phaseDetail = row?.phaseDetail, reading = row?.reading ?? null, signs = row?.signs;
  const growth = row?.pick || row?.notice ? undefined : multibagger?.rows.find((r) => r.symbol === symbol && r.stage !== "dropped"); // the live setup goes first
  const call = useMemo(() => {
    if (analysis?.symbol !== symbol) return null;
    if (pos) return heldCall(pos, reading);
    // The lists the panel shows prices for; a listed stock not before its own order has loaded.
    const plan = row && (listed ? order : row.list === "radar" || growth) ? planFor(row, order) : null;
    return plan && planCall(plan, listed);
  }, [analysis?.symbol, symbol, pos, order, listed, row?.list, !!growth, reading, signs]); // eslint-disable-line react-hooks/exhaustive-deps
  // No buy to place and nothing held: say why, also when its prices are drawn, so the chart always answers "what is the call?".
  const need = growth && needOf(growth, false);
  const note = data && growth && need && !pos && has("call") ? { ...NEED[need], tag: NEED[need].label, say: sayOf(growth, need) }
    : data && !growth && has("call") && said && said.action !== "buy" ? { ...said, tone: TAG_TONE[said.action] } : null;
  // Phase of the timeframe on screen; 4H shows the Daily phase.
  const phase = interval === "4h" ? phaseDetail?.current ?? data?.phase?.higher : data?.phase?.current;
  const stale = !!analysis && (analysisLoading || analysis.symbol !== symbol || analysis.interval !== interval);

  return (
    <section className="flex h-full min-h-0 min-w-0 flex-col" aria-label="Chart">
      <div className="@container h-9 shrink-0 border-b border-hairline">
        {/* One line at every width: the least needed figures drop out first, and a phone can scroll the rest. */}
        <div className="flex h-full items-center gap-x-4 overflow-x-auto px-3 whitespace-nowrap">
        {symbol && <span className="text-[12px] font-semibold text-fg">{symbol}</span>}
        {c ? (
          <dl className="num flex items-baseline gap-x-3 text-[11px]">
            <dt className="sr-only">Date</dt><dd className="hidden text-fg-2 @min-[1080px]:block">{new Date(c.ts).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" })}</dd>
            {(["open", "high", "low", "close"] as const).map((k) => (
              <div key={k} className={cn("gap-1", k === "close" ? "flex" : q && !now ? "hidden @min-[1200px]:flex" : "hidden @min-[1000px]:flex")}><dt className="text-fg-3 uppercase">{k === "close" && now ? "LTP" : k[0]}</dt><dd className="text-fg">{fmt(c[k])}</dd></div>
            ))}
            {chg !== null && <dd className={chg >= 0 ? "text-bull" : "text-bear"}>{chg >= 0 ? "+" : ""}{chg.toFixed(2)}%</dd>}
            {q && !now && (
              <div className="flex gap-1" title="Last price today">
                <dt className="text-fg-3">LTP</dt>
                <dd className="text-fg">{fmt(q.ltp)}</dd>
                {q.change_pct !== null && <dd className={q.change_pct >= 0 ? "text-bull" : "text-bear"}>{q.change_pct >= 0 ? "+" : ""}{q.change_pct.toFixed(2)}%</dd>}
              </div>
            )}
            {volumeOn && c.volume > 0 && (
              <div className="flex gap-1" title="Volume, and how many times the average of the 20 candles before">
                <dt className="text-fg-3">Vol</dt><dd className="text-fg">{shortVolume(c.volume)}</dd>
                {usual[i] ? <dd className={c.volume >= LEAD_VOLUME * usual[i]! ? "text-bull" : "text-fg-2"}>{(Math.floor((c.volume / usual[i]!) * 10) / 10).toFixed(1)}x</dd> : null}
              </div>
            )}
            {against?.[i] != null && (
              <div className="flex gap-1" title="What the stock made in the 3 months up to this candle, less what the Nifty 50 made">
                <dt className="text-fg-3">vs Nifty</dt><dd className={against[i]! >= 0 ? "text-bull" : "text-bear"}>{against[i]! >= 0 ? "+" : "−"}{Math.abs(against[i]!).toFixed(1)}%</dd>
              </div>
            )}
            {liveFailed ? <dd className="font-sans text-warn">{liveAt ? `Prices stopped at ${clock(liveAt)}` : "No live prices"}</dd>
              : q && liveAt && <dd className="text-fg-3" title="When this price was read. It refreshes every 15 seconds while the market is open.">{clock(liveAt)}</dd>}
          </dl>
        ) : <span className="text-[12px] text-fg-3">{offline || analysisLoading ? "" : analysisError}</span>}
        {data && (
          <div className="ml-auto flex items-center gap-3 text-[11px]">
            <span><span className="label mr-1 text-[10px]">Ext</span><span className={trendTone(data.external.trend)}>{data.external.trend}</span></span>
            <span><span className="label mr-1 text-[10px]">Int</span><span className={trendTone(data.internal.trend)}>{data.internal.trend}</span></span>
            {phase && (
              <span className="flex items-center" title={phase.reason}>
                <span className="label mr-1.5 text-[10px]">Phase</span><PhaseMark phase={phase.phase} early={phase.confidence === "early"} />
              </span>
            )}
          </div>
        )}
        </div>
      </div>

      <div className="flex h-9 shrink-0 items-center gap-1 overflow-x-auto border-b border-hairline px-2">
        <div role="radiogroup" aria-label="Chart timeframe" className="mr-1 flex h-6 shrink-0 items-center rounded-sm border border-hairline">
          {TIMEFRAMES.map((t, i) => (
            <button key={t.interval} type="button" role="radio" aria-checked={interval === t.interval} onClick={() => setInterval(t.interval)}
              title={t.title}
              className={cn("num flex h-full items-center px-2 text-[11px] text-fg-2 transition-colors hover:text-fg", i > 0 && "border-l border-hairline",
                interval === t.interval && "bg-cta-tint text-fg")}>
              {t.label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1" role="group" aria-label="Indicators">
          {INDICATORS.filter((x) => x.on.includes(interval)).map((x) => (
            <button key={x.key} type="button" title={x.title} aria-pressed={has(x.key)} onClick={() => toggle(x.key)}
              className={cn("flex h-6 shrink-0 items-center gap-1.5 rounded-sm border px-2 text-[11px] whitespace-nowrap transition-colors",
                has(x.key) ? "border-cta/50 bg-cta-tint text-fg" : "border-transparent text-fg-3 hover:bg-elevated hover:text-fg-2")}>
              {x.swatch && <span aria-hidden className={cn("h-0.5 w-3", !has(x.key) && "opacity-50")} style={{ background: x.swatch }} />}
              {x.label}
            </button>
          ))}
        </div>
      </div>

      <div className={cn("relative min-h-0 flex-1 transition-opacity", stale && "opacity-50")}>
        {analysis && (
          <div className="absolute inset-0">
            <PriceChart key={theme} candles={analysis.candles} today={today} interval={analysis.interval} call={has("call") ? call : null} shown={shown} selected={pinned} onHover={setHover}
              onSelect={(x) => setPinned((p) => (p === x ? null : x))} initialBars={interval === "1w" ? 120 : 160} />
          </div>
        )}
        {note && !stale && (
          <p className="pointer-events-none absolute top-2 left-2 z-10 flex max-w-[calc(100%-96px)] items-center gap-2 rounded-sm border border-hairline bg-panel px-2 py-1 text-[12px] leading-snug text-fg" role="status">
            <span className={cn("inline-flex h-5 shrink-0 items-center rounded-sm border px-1.5 text-[11px] font-medium", note.tone)}>{note.tag}</span>
            {note.say}
          </p>
        )}
        {(analysisLoading || (!analysis && !analysisError && !offline && (!!symbol || scanning))) && (
          <div className="absolute inset-0 flex items-center justify-center">
            <SutraLoader label="Loading chart" />
          </div>
        )}
      </div>
    </section>
  );
}
