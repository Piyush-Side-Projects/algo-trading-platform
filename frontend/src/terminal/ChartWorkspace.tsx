// Center workspace: full-height Lightweight Charts canvas with today's live candle and the lines of the call.
import { useMemo, useState } from "react";
import PriceChart, { withToday } from "../components/PriceChart";
import { useTheme } from "../theme";
import { cn } from "@/lib/utils";
import type { Candle, Trend } from "../types";
import { TIMEFRAMES, useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { PhaseMark } from "./bits";
import { chartCall } from "./chartCall";
import { TAG_TONE, readCall } from "./call";
import { NEED, needOf, sayOf } from "./multibagger";

const NONE: Candle[] = [];
const clock = (ms: number) => new Date(ms).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
const trendTone = (t: Trend | null | undefined) => (t === "bullish" ? "text-bull" : t === "bearish" ? "text-bear" : "text-fg-2");

export default function ChartWorkspace() {
  const { analysis, analysisError, analysisLoading, symbol, interval, setInterval, offline, scanning, live, liveAt, liveFailed, liveCandles, selectedRow: row, calls, buys, multibagger } = useDesk();
  const q = live[symbol];
  const [theme] = useTheme();
  const [hover, setHover] = useState<number | null>(null);
  const [pinned, setPinned] = useState<number | null>(null);
  // The strip only describes the open stock: while another stock's chart is still drawn (faded, loading), it stays empty.
  const data = analysis && analysis.symbol === symbol ? analysis : null;
  const today = data && data.interval === interval ? liveCandles : NONE;
  const candles = useMemo(() => (data ? withToday(data.candles, today) : []), [data, today]);
  const i = hover ?? pinned ?? candles.length - 1;
  const c = candles[i] ?? null;
  const prev = candles[i - 1] ?? null;
  const now = !!c && today.length > 0 && i === candles.length - 1; // the candle still moving: its close is the last price
  // The live figure is the change since yesterday's close on every timeframe, like the lists; another candle's is since the one before it.
  const chg = now && q?.change_pct != null ? q.change_pct : c && prev ? ((c.close - prev.close) / prev.close) * 100 : null;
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
  const said = data && row && !growth && !pos ? readCall(row, buys) : null;
  const note = data && growth && need && !pos ? { ...NEED[need], tag: NEED[need].label, say: sayOf(growth, need) }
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
        <div role="radiogroup" aria-label="Chart timeframe" className="flex h-6 shrink-0 items-center rounded-sm border border-hairline">
          {TIMEFRAMES.map((t, i) => (
            <button key={t.interval} type="button" role="radio" aria-checked={interval === t.interval} onClick={() => setInterval(t.interval)}
              title={t.title}
              className={cn("num flex h-full items-center px-2 text-[11px] text-fg-2 transition-colors hover:text-fg", i > 0 && "border-l border-hairline",
                interval === t.interval && "bg-cta-tint text-fg")}>
              {t.label}
            </button>
          ))}
        </div>
        {c ? (
          <dl className="num flex items-baseline gap-x-3 text-[11px]">
            <dt className="sr-only">Date</dt><dd className="hidden text-fg-2 @min-[1080px]:block">{new Date(c.ts).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" })}</dd>
            {(["open", "high", "low", "close"] as const).map((k) => (
              <div key={k} className={cn("gap-1", k === "close" ? "flex" : q && !now ? "hidden @min-[1200px]:flex" : "hidden @min-[960px]:flex")}><dt className="text-fg-3 uppercase">{k === "close" && now ? "LTP" : k[0]}</dt><dd className="text-fg">{fmt(c[k])}</dd></div>
            ))}
            {chg !== null && <dd className={chg >= 0 ? "text-bull" : "text-bear"}>{chg >= 0 ? "+" : ""}{chg.toFixed(2)}%</dd>}
            {q && !now && (
              <div className="flex gap-1" title="Last price today">
                <dt className="text-fg-3">LTP</dt>
                <dd className="text-fg">{fmt(q.ltp)}</dd>
                {q.change_pct !== null && <dd className={q.change_pct >= 0 ? "text-bull" : "text-bear"}>{q.change_pct >= 0 ? "+" : ""}{q.change_pct.toFixed(2)}%</dd>}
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

      <div className={cn("relative min-h-0 flex-1 transition-opacity", stale && "opacity-50")}>
        {analysis && (
          <div className="absolute inset-0">
            <PriceChart key={theme} candles={analysis.candles} today={today} interval={analysis.interval} call={call} selected={pinned} onHover={setHover}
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
