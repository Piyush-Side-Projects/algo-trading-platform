// Center workspace: full-height Lightweight Charts canvas with toggleable SMC overlays.
import { useMemo, useState } from "react";
import StructureChart, { type Layers } from "../components/StructureChart";
import { NO_LAYERS } from "./layers";
import { useTheme } from "../theme";
import { cn } from "@/lib/utils";
import type { Trend } from "../types";
import { TIMEFRAMES, useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { PhaseMark } from "./bits";
import { chartCall } from "./chartCall";
import { TAG_TONE, readCall } from "./call";
import { NEED, needOf, sayOf } from "./multibagger";

type Overlay = "call" | "swings" | "structure" | "retests" | "ob" | "fvg" | "breaker" | "pd" | "ote" | "idm" | "liquidity" | "volume" | "vp";
const OVERLAYS: { key: Overlay; label: string; title: string }[] = [
  { key: "call", label: "Call", title: "The call: price, stop-loss and the 50-day average it is sold under, or the 20-day high to beat. Dashed = not a buy yet" },
  { key: "swings", label: "Swings", title: "Swing points HH / HL / LH / LL" },
  { key: "structure", label: "BOS/CHoCH", title: "Breaks of structure and changes of character" },
  { key: "retests", label: "Retests", title: "Retest / confirmed / reclaimed markers after each BOS and CHoCH" },
  { key: "ob", label: "OB", title: "Valid order blocks" },
  { key: "fvg", label: "FVG", title: "Fair value gaps and OB + FVG confluence" },
  { key: "breaker", label: "Breaker", title: "Breaker and mitigation blocks" },
  { key: "pd", label: "P/D 50%", title: "Premium / discount of the latest impulse, 50% equilibrium" },
  { key: "ote", label: "OTE 62–79", title: "Optimal trade entry band and 70.5% line" },
  { key: "idm", label: "IDM", title: "Inducement levels and golden-rule entries" },
  { key: "liquidity", label: "Liquidity", title: "Untaken external liquidity (previous day / week / month highs and lows, equal highs / lows) and sweeps" },
  { key: "volume", label: "Vol", title: "Volume bars" },
  { key: "vp", label: "VP", title: "Volume profile of the candles on screen: heavy rows, value area high / low and the POC" },
];
// A clean chart by default: only the call. Everything else is one toggle away.
const DEFAULT_ON: Overlay[] = ["call", "volume"];

// Start from a quiet chart: every layer off, then switch on what the overlay toggles ask for.
function layersFor(on: Set<Overlay>): Layers {
  const has = (k: Overlay) => on.has(k);
  return {
    ...NO_LAYERS,
    externalSwings: has("swings"),
    externalEvents: has("structure"), confirmation: has("structure") && has("retests"),
    orderBlocks: has("ob"),
    fvgs: has("fvg"), confluence: has("fvg") && has("ob"),
    breakers: has("breaker"),
    premiumDiscount: has("pd"),
    ote: has("ote"),
    inducement: has("idm"),
    keyLevels: has("liquidity"), sweeps: has("liquidity"),
    plan: has("call"),
    volume: has("volume"),
    volumeProfile: has("vp"),
  };
}

const trendTone = (t: Trend | null | undefined) => (t === "bullish" ? "text-bull" : t === "bearish" ? "text-bear" : "text-fg-2");

export default function ChartWorkspace() {
  const { analysis, analysisError, analysisLoading, symbol, interval, setInterval, offline, scanning, live, selectedRow: row, calls, buys, multibagger } = useDesk();
  const q = live[symbol];
  const [theme] = useTheme();
  const [on, setOn] = useState<Set<Overlay>>(() => new Set(DEFAULT_ON));
  const [hover, setHover] = useState<number | null>(null);
  const [pinned, setPinned] = useState<number | null>(null);
  const layers = useMemo(() => layersFor(on), [on]);
  const toggle = (k: Overlay) => setOn((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });

  // The strip only describes the open stock: while another stock's chart is still drawn (faded, loading), it stays empty.
  const data = analysis && analysis.symbol === symbol ? analysis : null;
  const i = hover ?? pinned ?? (data ? data.candles.length - 1 : null);
  const c = data && i !== null ? data.candles[i] : null;
  const prev = data && i ? data.candles[i - 1] : null;
  const chg = c && prev ? ((c.close - prev.close) / prev.close) * 100 : null;
  const pd = data?.premium_discount.current;
  const fmt = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  // The call is read on the Daily and drawn on whichever timeframe is open. Memoised on its parts, not the row: the
  // row is rebuilt with every live price.
  const pos = calls.find((x) => x.symbol === symbol);
  const buy = row?.buy, list = row?.list, beat = row?.beat, phaseDetail = row?.phaseDetail;
  const call = useMemo(() => (analysis?.symbol === symbol ? chartCall(row, pos) : null),
    [analysis?.symbol, symbol, pos, buy, list, beat]); // eslint-disable-line react-hooks/exhaustive-deps
  // No order and nothing held: say why, so an empty-looking chart still answers "what is the call?".
  const growth = row?.buy ? undefined : multibagger?.rows.find((r) => r.symbol === symbol && r.stage !== "dropped"); // a live buy goes first
  const need = growth && needOf(growth, false);
  const said = data && row && !growth && !pos && on.has("call") ? readCall(row, buys) : null;
  const note = data && growth && need && !pos && on.has("call") ? { ...NEED[need], tag: NEED[need].label, say: sayOf(growth, need) }
    : said && said.action !== "buy" ? { ...said, tone: TAG_TONE[said.action] } : null;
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
            <dt className="sr-only">Date</dt><dd className="hidden text-fg-2 @min-[900px]:block">{new Date(c.ts).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" })}</dd>
            {(["open", "high", "low", "close"] as const).map((k) => (
              <div key={k} className={cn("gap-1", k === "close" ? "flex" : q ? "hidden @min-[1040px]:flex" : "hidden @min-[720px]:flex")}><dt className="text-fg-3 uppercase">{k[0]}</dt><dd className="text-fg">{fmt(c[k])}</dd></div>
            ))}
            {chg !== null && <dd className={chg >= 0 ? "text-bull" : "text-bear"}>{chg >= 0 ? "+" : ""}{chg.toFixed(2)}%</dd>}
            {q && (
              <div className="flex gap-1" title="Live price, refreshed every 15 seconds while the market is open">
                <dt className="text-fg-3">LTP</dt>
                <dd className="text-fg">{fmt(q.ltp)}</dd>
                {q.change_pct !== null && <dd className={q.change_pct >= 0 ? "text-bull" : "text-bear"}>{q.change_pct >= 0 ? "+" : ""}{q.change_pct.toFixed(2)}%</dd>}
              </div>
            )}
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
            {pd && <span className="num hidden @min-[960px]:inline"><span className="label mr-1 font-sans text-[10px]">EQ</span><span className="text-fg">{fmt(pd.equilibrium)}</span></span>}
          </div>
        )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-hairline px-2 py-1">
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
        <div className="flex items-center gap-1" role="group" aria-label="Chart overlays">
        {OVERLAYS.map((o) => (
          <button key={o.key} type="button" title={o.title} aria-pressed={on.has(o.key)} onClick={() => toggle(o.key)}
            className={cn("h-6 shrink-0 rounded-sm border px-2 text-[11px] whitespace-nowrap transition-colors",
              on.has(o.key) ? "border-cta/50 bg-cta-tint text-fg" : "border-transparent text-fg-3 hover:bg-elevated hover:text-fg-2")}>
            {o.label}
          </button>
        ))}
        </div>
      </div>

      <div className={cn("relative min-h-0 flex-1 transition-opacity", stale && "opacity-50")}>
        {analysis && (
          <div className="absolute inset-0">
            <StructureChart key={theme} data={analysis} layers={layers} selected={pinned} onHover={setHover}
              onSelect={(x) => setPinned((p) => (p === x ? null : x))} height="100%" call={call} initialBars={interval === "1w" ? 120 : 160} />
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
