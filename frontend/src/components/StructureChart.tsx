// Candlestick chart drawn with TradingView's open-source Lightweight Charts library.
// Every marking (swings, BOS/CHoCH, candle types) comes from our own backend analysis.
import { useEffect, useRef } from "react";
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { chartColors } from "./chartTheme";
import { ZonesPrimitive, type Zone } from "./zones";
import { BandsPrimitive, type Band } from "./bands";
import { ProfilePrimitive, type ProfileSettings } from "./profile";
import type { StageSetup, VolumeTag, AnalysisResult, BosRetest, Fvg, OrderBlock, Pool, ChochConfirmation, ChochStrength, Pattern, StructureEvent, StructureResult, Swing, SwingLevel } from "../types";

export interface Layers {
  externalSwings: boolean;
  externalEvents: boolean;
  internalSwings: boolean;
  internalEvents: boolean;
  realignments: boolean;
  patterns: Record<Pattern, boolean>;
  volume: boolean;
  minLevel: SwingLevel; // hide swings below this significance
  pullbacks: boolean;
  confirmation: boolean; // retest / confirmed / failed markers after each CHoCH
  activePools: boolean; // liquidity pools not yet taken
  takenPools: boolean; // pools already swept, tapped or broken
  sweeps: boolean;
  roundNumbers: boolean;
  orderBlocks: boolean; // valid OBs
  obCandidates: boolean; // OBs meeting fewer criteria than required
  usedOrderBlocks: boolean; // OBs already invalidated
  fvgs: boolean; // live fair value gaps (fresh, entered, partial, mitigated)
  usedFvgs: boolean; // invalidated gaps
  weakFvgs: boolean; // gaps below the strong score
  confluence: boolean; // highlight OB + FVG overlap
  volumeProfile: boolean; // horizontal volume-at-price for the candles on screen
  volumeTags: boolean; // vol✓ / vol? on BOS, CHoCH, sweep and FVG labels
  sessions: boolean; // opening / lull / closing shading (intraday)
  openingRange: boolean;
  prevDay: boolean; // previous day high / low
  sweepSetups: boolean; // range sweep setups with entry, stop and target
  absorption: boolean; // tight ranges at key levels and their breakout
  flowReactions: boolean; // defense / unchallenged / defender exited / conflict at key levels
  commitment: boolean; // large candle + high volume (genuine) vs low volume (thin)
  sdZones: boolean; // live supply and demand zones
  usedSdZones: boolean; // invalidated zones
  sdSetups: boolean; // zone entries with stop and target
  cfGrades: boolean; // grade A/B confluence setups at zones
  cfAll: boolean; // also grade C/D (weak: cut size or pass)
  premiumDiscount: boolean; // premium / discount shading of the latest impulse range
  pastRanges: boolean; // earlier ranges (replaced or broken)
  inducement: boolean; // inducement levels (IDM), their sweep and the golden-rule entry
  breaks: boolean; // key-level breaks labelled sweep / breakout / mixed, with retest and reversal entries
  breakers: boolean; // breaker / mitigation blocks (flipped order blocks)
  amd: boolean; // period open line, accumulation box, manipulation and AMD entries
  ote: boolean; // OTE zone (62-79%, 70.5% line) of qualifying legs, entries with T1 and final target
  plan?: boolean; // the live call only: swept level, buy zone, stop, T1, stepping stones and the final target
  keyLevels?: boolean; // ranked untaken external liquidity around the price (PDH / PWH / PMH, equal highs / lows, swings)
}

export const FVG_STATUS_TEXT: Record<Fvg["status"], string> = {
  fresh: "fresh", entered: "price inside", partial: "partially mitigated (downgraded)", mitigated: "mitigated (rejected)",
  invalidated: "invalidated",
};

export const OB_STATUS_TEXT: Record<OrderBlock["status"], string> = {
  untouched: "untouched", mitigating: "price in the zone", held: "mitigated and held", invalidated: "invalidated",
};
const obLabel = (o: OrderBlock) => `${o.valid ? "OB" : "ob?"}${o.direction === "bullish" ? "+" : "−"} ${o.criteria_met}/3`;

const BSL = "#f472b6", SSL = "#22d3ee";
export const poolName = (p: Pool) =>
  p.kind === "equal" ? `${p.side === "buy_side" ? "EQH" : "EQL"} ×${p.touches}` : p.side === "buy_side" ? "BSL" : "SSL";

export const STRENGTH_TEXT: Record<ChochStrength, string> = { strong: "strong", weak: "weak", sweep: "sweep", pending: "…" };
export const CONFIRMATION_TEXT: Record<ChochConfirmation, string> = {
  awaiting: "awaiting new swing + retest", swing_formed: "new swing formed, awaiting retest",
  retest_held: "retest held, awaiting new swing", confirmed: "confirmed (new swing + retest held)", failed: "failed (level reclaimed)",
};

export const RETEST_TEXT: Record<BosRetest, string> = {
  awaiting: "awaiting retest", retest_held: "retest held", failed: "failed (closed back through)", no_retest: "ran without a retest",
};

// volume only confirms (vol✓) or questions (vol?) a structural candle; average volume adds nothing.
export const volMark = (v: VolumeTag | null | undefined) => (!v ? "" : v.verdict === "confirms" ? " vol✓" : v.verdict === "questions" ? " vol?" : "");

function eventTag(e: StructureEvent, internal: boolean) {
  const base = `${internal ? "i" : ""}${e.kind}`;
  if (e.kind !== "CHoCH") return internal || !e.strength ? base : `${base} · ${e.strength}`;
  const n = e.confirmed_reversal ? " ✓" : e.choch_count ? ` ${e.choch_count}` : "";
  return internal ? base + n : `${base}${n} · ${STRENGTH_TEXT[e.strength ?? "pending"]}`;
}

export const LEVEL_RANK: Record<SwingLevel, number> = { minor: 0, intermediate: 1, major: 2 };
export const visibleSwings = (s: StructureResult, min: SwingLevel) => s.swings.filter((w) => LEVEL_RANK[w.level] >= LEVEL_RANK[min]);

// Marker text: minor in lower case (hh), intermediate as is (HH), major with a star (HH★).
function swingText(w: Swing) {
  const base = w.label ?? (w.kind === "high" ? "SH" : "SL");
  return w.level === "minor" ? base.toLowerCase() : w.level === "major" ? `${base}★` : base;
}
const LEVEL_SIZE: Record<SwingLevel, number> = { minor: 0.4, intermediate: 0.8, major: 1.3 };

export const PATTERN_INFO: Record<Pattern, { label: string; short: string }> = {
  bullish_marubozu: { label: "Bullish marubozu", short: "M" },
  bearish_marubozu: { label: "Bearish marubozu", short: "M" },
  doji: { label: "Doji", short: "D" },
  hammer: { label: "Hammer", short: "H" },
  inverted_hammer: { label: "Inverted hammer", short: "IH" },
  bullish_engulfing: { label: "Bullish engulfing", short: "E" },
  bearish_engulfing: { label: "Bearish engulfing", short: "E" },
};

// Theme colours: refreshed from the CSS tokens each time a chart is built (the chart remounts on a theme switch).
let CHART = chartColors();
let UP = CHART.bull, DOWN = CHART.bear, MUTED = CHART.text, ACCENT = CHART.accent, AMBER = CHART.warn;
const PURPLE = "#8b5cf6";
function refreshColors() {
  CHART = chartColors();
  UP = CHART.bull; DOWN = CHART.bear; MUTED = CHART.text; ACCENT = CHART.accent; AMBER = CHART.warn;
}
const IST_OFFSET = 5.5 * 3600; // Lightweight Charts shows UTC; shift so axis labels read in IST.

export const toTime = (ts: string) => (Math.floor(Date.parse(ts) / 1000) + IST_OFFSET) as UTCTimestamp;

const bullishPattern = (p: Pattern) => p.startsWith("bullish") || p === "hammer";
const bearishPattern = (p: Pattern) => p.startsWith("bearish") || p === "inverted_hammer";

function structureMarkers(s: StructureResult, swings: boolean, events: boolean, internal: boolean, minLevel: SwingLevel, vol = false): SeriesMarker<Time>[] {
  const out: SeriesMarker<Time>[] = [];
  if (swings) {
    for (const sw of visibleSwings(s, minLevel)) {
      const good = sw.label === "HH" || sw.label === "HL";
      const bad = sw.label === "LH" || sw.label === "LL";
      out.push({
        time: toTime(sw.ts), position: sw.kind === "high" ? "aboveBar" : "belowBar", shape: "circle",
        color: internal ? PURPLE : good ? UP : bad ? DOWN : MUTED, size: internal ? 0.4 : LEVEL_SIZE[sw.level],
        text: internal ? undefined : swingText(sw),
      });
    }
  }
  if (events) {
    for (const e of s.events) {
      const tag = eventTag(e, internal) + (vol && !internal ? volMark(e.volume) : "");
      out.push({
        time: toTime(e.ts), position: e.direction === "bullish" ? "aboveBar" : "belowBar",
        shape: e.direction === "bullish" ? "arrowUp" : "arrowDown",
        color: e.kind === "BOS" ? (internal ? PURPLE : ACCENT) : AMBER, text: tag, size: internal ? 0.6 : 1,
      });
    }
  }
  return out;
}

const CLOSED = new Set(["stopped", "final", "t1_then_be"]);
const LIVE = new Set(["waiting", "forming", "entry"]);
// The call worth drawing: a long setup whose buy zone is still ahead or whose trade is still open.
// Only a setup that passed every step (trade on) or is ready for a limit buy; anything else stays off the chart.
export function liveSetup(data: AnalysisResult): StageSetup | null {
  const s = data.seven_stage.current;
  if (!s || s.direction !== "bullish" || s.stop == null || s.ote_state == null || !LIVE.has(s.ote_state)) return null;
  if (!(s.first_failed === null || s.plan_ready)) return null;
  const o = data.ote.setups.find((x) => x.id === s.ote_id);
  if ((o && CLOSED.has(o.outcome)) || (s.outcome && CLOSED.has(s.outcome))) return null;
  return s;
}
const px = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

interface Props {
  data: AnalysisResult;
  layers: Layers;
  selected: number | null;
  onHover: (index: number | null) => void;
  onSelect: (index: number) => void;
  onVisibleRange?: (from: number, to: number) => void; // candle indexes on screen
  height?: number | string; // a number of px, or "100%" to fill a sized parent
  profile?: ProfileSettings;
  extraZones?: Zone[]; // drawn on top of the analysis markings (e.g. multi-timeframe zones)
  extraMarkers?: SeriesMarker<Time>[];
  initialBars?: number; // show only the last N candles at first (the rest stays scrollable)
}

export default function StructureChart({ data, layers, selected, onHover, onSelect, onVisibleRange, height = 520, profile, extraZones, extraMarkers, initialBars }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const candles = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volume = useRef<ISeriesApi<"Histogram"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const lines = useRef<ISeriesApi<"Line">[]>([]);
  const priceLines = useRef<IPriceLine[]>([]);
  const zones = useRef<ZonesPrimitive | null>(null);
  const prof = useRef<ProfilePrimitive | null>(null);
  const bands = useRef<BandsPrimitive | null>(null);
  const indexByTime = useRef(new Map<number, number>());
  const handlers = useRef({ onHover, onSelect, onVisibleRange });
  handlers.current = { onHover, onSelect, onVisibleRange };

  // Create the chart once (per theme: the parent remounts it with a new key when the theme changes).
  useEffect(() => {
    refreshColors();
    const c = createChart(box.current!, {
      height: typeof height === "number" ? height : undefined, autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: MUTED, fontFamily: CHART.font, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { color: CHART.grid }, horzLines: { color: CHART.grid } },
      rightPriceScale: { borderColor: CHART.border },
      timeScale: { borderColor: CHART.border, timeVisible: true, secondsVisible: false },
      crosshair: { mode: CrosshairMode.Normal },
    });
    candles.current = c.addSeries(CandlestickSeries, {
      upColor: UP, downColor: DOWN, borderUpColor: UP, borderDownColor: DOWN, wickUpColor: UP, wickDownColor: DOWN,
    });
    volume.current = c.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
    markers.current = createSeriesMarkers(candles.current, []);
    zones.current = new ZonesPrimitive();
    zones.current.labelBg = CHART.canvas;
    candles.current.attachPrimitive(zones.current);
    bands.current = new BandsPrimitive();
    candles.current.attachPrimitive(bands.current);
    prof.current = new ProfilePrimitive();
    candles.current.attachPrimitive(prof.current);
    const idx = (t: Time | undefined) => (t === undefined ? null : indexByTime.current.get(t as number) ?? null);
    c.subscribeCrosshairMove((p) => handlers.current.onHover(idx(p.time)));
    c.subscribeClick((p) => { const i = idx(p.time); if (i !== null) handlers.current.onSelect(i); });
    c.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (r) handlers.current.onVisibleRange?.(Math.max(0, Math.ceil(r.from)), Math.floor(r.to));
    });
    chart.current = c;
    return () => { c.remove(); chart.current = null; lines.current = []; priceLines.current = []; };
  }, [height]);

  // Price + volume data.
  useEffect(() => {
    indexByTime.current = new Map(data.candles.map((k, i) => [toTime(k.ts) as number, i]));
    candles.current!.setData(data.candles.map((k) => ({ time: toTime(k.ts), open: k.open, high: k.high, low: k.low, close: k.close })));
    volume.current!.setData(data.candles.map((k, i) => ({
      // brighter bars = volume above the recent average, faint = below it.
      time: toTime(k.ts), value: k.volume,
      color: `rgba(${k.close >= k.open ? "22,163,74" : "220,38,38"},${({ high: 0.75, average: 0.35, low: 0.15 })[data.volume.candles[i]?.level ?? "average"]})`,
    })));
    const n = data.candles.length;
    // With a live call on the chart, leave about a fifth of the width blank on the right for its labels.
    const room = (layers.plan && liveSetup(data)) || (layers.keyLevels && data.key_levels?.length) ? Math.round((initialBars && n > initialBars ? initialBars : n) * 0.3) : 2;
    if (initialBars && n > initialBars) chart.current!.timeScale().setVisibleLogicalRange({ from: n - initialBars, to: n + room });
    else if (room > 2) chart.current!.timeScale().setVisibleLogicalRange({ from: 0, to: n + room });
    else chart.current!.timeScale().fitContent();
  }, [data, initialBars, layers.plan, layers.keyLevels]);

  useEffect(() => { volume.current!.applyOptions({ visible: layers.volume }); }, [layers.volume]);
  useEffect(() => {
    prof.current!.set(data.candles, profile ?? { bins: 24, hvn: 1.5, lvn: 0.5 }, layers.volumeProfile);
  }, [data, profile, layers.volumeProfile]);
  useEffect(() => { chart.current!.applyOptions({ timeScale: { timeVisible: data.interval !== "1d" } }); }, [data.interval]);

  // Markings: markers + one short line per BOS/CHoCH from the broken swing to the breaking candle.
  useEffect(() => {
    const c = chart.current!;
    lines.current.forEach((l) => c.removeSeries(l));
    lines.current = [];
    priceLines.current.forEach((l) => candles.current!.removePriceLine(l));
    priceLines.current = [];

    const m: SeriesMarker<Time>[] = [
      ...structureMarkers(data.external, layers.externalSwings, layers.externalEvents, false, layers.minLevel, layers.volumeTags),
      ...structureMarkers(data.internal, layers.internalSwings, layers.internalEvents, true, "minor"),
    ];
    for (const a of data.candle_analysis) {
      for (const p of a.patterns) {
        if (!layers.patterns[p]) continue;
        const bull = bullishPattern(p), bear = bearishPattern(p);
        m.push({
          time: toTime(a.ts), position: bull ? "belowBar" : bear ? "aboveBar" : "inBar",
          shape: bull ? "arrowUp" : bear ? "arrowDown" : "square", size: 0.5,
          color: bull ? "#86efac" : bear ? "#fca5a5" : "#cbd5e1", text: PATTERN_INFO[p].short,
        });
      }
    }
    if (layers.pullbacks) {
      for (const p of data.external.pullbacks) {
        m.push({ time: toTime(p.ts), position: p.trend === "bullish" ? "belowBar" : "aboveBar", shape: "circle", color: "#38bdf8", text: "PB held", size: 0.5 });
      }
    }
    if (layers.confirmation && layers.externalEvents) {
      for (const e of data.external.events) {
        const pos = e.direction === "bearish" ? "aboveBar" : "belowBar";
        const at = (i: number | null, text: string, color: string) => {
          if (i !== null && data.candles[i]) m.push({ time: toTime(data.candles[i].ts), position: pos, shape: "square", color, text, size: 0.5 });
        };
        if (e.kind === "BOS") {
          at(e.retest_index, "BOS retest", "#38bdf8");
          at(e.failed_index, "BOS failed", MUTED);
          continue;
        }
        if (e.retest_index !== e.confirmed_index) at(e.retest_index, "Retest", "#38bdf8");
        at(e.confirmed_index, "Confirmed", UP);
        at(e.failed_index, "Reclaimed", MUTED);
      }
    }
    if (layers.sweeps) {
      for (const sw of data.liquidity.sweeps) {
        const bull = sw.direction === "bullish";
        const tag = `${sw.side === "buy_side" ? (sw.pool_kind === "equal" ? "EQH" : "BSL") : (sw.pool_kind === "equal" ? "EQL" : "SSL")} sweep`;
        m.push({
          time: toTime(sw.ts), position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown",
          color: sw.side === "buy_side" ? BSL : SSL, size: 1,
          text: `${tag}${sw.status === "held" ? " ✓" : sw.status === "broke_through" ? " ✗" : " …"}${layers.volumeTags ? volMark(sw.volume) : ""}`,
        });
      }
    }
    if (layers.realignments) {
      for (const r of data.realignments) {
        m.push({ time: toTime(r.ts), position: r.direction === "bullish" ? "belowBar" : "aboveBar", shape: "circle", color: AMBER, text: "Realign", size: 0.8 });
      }
    }
    if (selected !== null && data.candles[selected]) {
      m.push({ time: toTime(data.candles[selected].ts), position: "aboveBar", shape: "arrowDown", color: CHART.fg, size: 0.8 });
    }

    const addLines = (s: StructureResult, internal: boolean) => {
      for (const e of s.events) {
        const l = c.addSeries(LineSeries, {
          color: e.kind === "BOS" ? (internal ? PURPLE : ACCENT) : AMBER, lineWidth: internal ? 1 : 2,
          lineStyle: internal ? LineStyle.Dotted : LineStyle.Dashed,
          lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false,
        });
        l.setData([{ time: toTime(e.swing_ts), value: e.level }, { time: toTime(e.ts), value: e.level }]);
        lines.current.push(l);
      }
    };
    const last = data.candles.at(-1);
    for (const p of data.liquidity.pools) {
      const active = p.status === "active";
      if (p.status === "merged" || (active ? !layers.activePools : !layers.takenPools) || !last) continue;
      const end = active ? last.ts : p.end_ts!;
      if (toTime(end) <= toTime(p.start_ts)) continue;
      const l = c.addSeries(LineSeries, {
        color: p.side === "buy_side" ? BSL : SSL, lineWidth: p.kind === "equal" ? 2 : 1,
        lineStyle: active ? LineStyle.Solid : LineStyle.SparseDotted,
        lastValueVisible: active, priceLineVisible: false, crosshairMarkerVisible: false, title: active ? poolName(p) : "",
      });
      l.setData([{ time: toTime(data.candles[p.swing_indexes[0]].ts), value: p.level }, { time: toTime(end), value: p.level }]);
      lines.current.push(l);
    }
    const z: Zone[] = [];
    for (const o of data.order_blocks) {
      if (o.valid ? !layers.orderBlocks : !layers.obCandidates) continue;
      if (o.status === "invalidated" && !layers.usedOrderBlocks) continue;
      const endIdx = o.status === "invalidated" ? o.invalidated_index! : data.candles.length - 1;
      const bull = o.direction === "bullish";
      const alpha = o.valid ? 0.18 : 0.07;
      z.push({
        from: toTime(o.ts), to: toTime(data.candles[endIdx].ts), top: o.high, bottom: o.low,
        fill: bull ? `rgba(22,163,74,${alpha})` : `rgba(220,38,38,${alpha})`,
        border: o.status === "invalidated" ? "rgba(139,149,167,.6)" : bull ? "rgba(22,163,74,.7)" : "rgba(220,38,38,.7)",
        label: obLabel(o),
      });
      if (o.touch_index !== null && data.candles[o.touch_index]) {
        const held = o.status === "held", dead = o.status === "invalidated";
        const at = dead ? o.invalidated_index! : held ? o.reaction_index! : o.touch_index;
        m.push({
          time: toTime(data.candles[at].ts), position: bull ? "belowBar" : "aboveBar", shape: "circle",
          color: dead ? MUTED : held ? (bull ? UP : DOWN) : AMBER, size: 0.6,
          text: dead ? "OB broken" : held ? `OB held ${o.interpretation_score ?? ""}/3` : "In OB",
        });
      }
    }
    const lastIdx = data.candles.length - 1;
    for (const g of data.fvgs) {
      if (g.status === "invalidated" ? !layers.usedFvgs : !layers.fvgs) continue;
      if (g.strength === "weak" && !layers.weakFvgs) continue;
      const bull = g.direction === "bullish";
      const end = g.status === "invalidated" ? g.invalidated_index! : lastIdx;
      const a = g.strength === "strong" ? 0.16 : 0.07;
      const color = bull ? `rgba(56,189,248,${a})` : `rgba(251,146,60,${a})`;
      z.push({
        from: toTime(g.start_ts), to: toTime(data.candles[end].ts), top: g.top, bottom: g.bottom, fill: color,
        border: g.status === "invalidated" ? "rgba(139,149,167,.5)" : bull ? "rgba(56,189,248,.7)" : "rgba(251,146,60,.7)",
        label: `FVG${bull ? "+" : "−"} ${g.strength_score}/4${g.status === "partial" ? " ↓" : g.status === "mitigated" ? " ✓" : ""}${layers.volumeTags ? volMark(g.volume) : ""}`,
      });
    }
    if (layers.confluence) {
      for (const o of data.order_blocks) {
        if (!o.fvg_ids.length || o.status === "invalidated" || (o.valid ? !layers.orderBlocks : !layers.obCandidates)) continue;
        const gs = o.fvg_ids.map((id) => data.fvgs[id]).filter(Boolean);
        const top = Math.max(o.high, ...gs.map((g) => g.top)), bottom = Math.min(o.low, ...gs.map((g) => g.bottom));
        z.push({ from: toTime(o.ts), to: toTime(data.candles[lastIdx].ts), top, bottom, fill: "rgba(250,204,21,0.06)",
          border: "rgba(250,204,21,.9)", label: "OB+FVG" });
      }
    }
    // order flow.
    const of = data.order_flow;
    if (layers.absorption) {
      for (const a of of.absorptions) {
        const end = a.breakout_index ?? a.end_index;
        z.push({ from: toTime(data.candles[a.start_index].ts), to: toTime(data.candles[end].ts), top: a.high, bottom: a.low,
          fill: "rgba(148,163,184,.10)", border: "rgba(148,163,184,.7)",
          label: `ABS${a.status === "broke_up" ? " ↑" : a.status === "broke_down" ? " ↓" : a.status === "forming" ? " …" : ""}` });
      }
    }
    if (layers.flowReactions) {
      for (const r of of.reactions) {
        // Only the reads the outcome backed up: defense that held, unchallenged that broke, exits and conflicts.
        const shown = r.conflict || r.defender_exited || (r.approach === "defense" && r.outcome === "held") || (r.approach === "unchallenged" && r.outcome === "broke");
        if (!shown) continue;
        const sup = r.side === "support";
        const text = r.conflict ? "⚠ flow vs level" : r.defender_exited ? "OB exited" : r.approach === "defense" ? "defense" : "unchallenged";
        m.push({ time: toTime(data.candles[r.touch_index].ts), position: sup ? "belowBar" : "aboveBar", shape: "square",
          color: r.conflict ? "#f97316" : r.approach === "defense" ? "#a78bfa" : "#f472b6", size: 0.5, text });
      }
    }
    if (layers.commitment) {
      for (const f of of.candles) {
        if (!f.commitment) continue;
        const bull = data.candles[f.index].close >= data.candles[f.index].open;
        m.push({ time: toTime(data.candles[f.index].ts), position: bull ? "belowBar" : "aboveBar", shape: "circle",
          color: f.commitment === "genuine" ? "#22c55e" : "#8b95a7", size: 0.3, text: f.commitment === "genuine" ? "C" : "thin" });
      }
    }
    // supply and demand zones as ranges, with the nested order block and entries.
    for (const zn of data.zones) {
      const dead = zn.status === "invalidated";
      if (dead ? !layers.usedSdZones : !layers.sdZones) continue;
      const bull = zn.direction === "bullish";
      const end = dead ? zn.invalidated_index! : lastIdx;
      const a = zn.quality === "high" ? 0.16 : zn.quality === "medium" ? 0.11 : 0.06;
      z.push({ from: toTime(zn.ts), to: toTime(data.candles[end].ts), top: zn.top, bottom: zn.bottom,
        fill: bull ? `rgba(16,185,129,${a})` : `rgba(244,63,94,${a})`,
        border: dead ? "rgba(139,149,167,.5)" : bull ? "rgba(16,185,129,.8)" : "rgba(244,63,94,.8)",
        label: `${bull ? "Demand" : "Supply"} ${zn.score}/3 · ${zn.status === "tested" ? `${zn.visits.length} visit${zn.visits.length > 1 ? "s" : ""}` : zn.status}` });
      if (zn.ob_top !== null && zn.ob_bottom !== null && !dead)
        z.push({ from: toTime(zn.ts), to: toTime(data.candles[end].ts), top: zn.ob_top, bottom: zn.ob_bottom, fill: "transparent",
          border: bull ? "rgba(16,185,129,.9)" : "rgba(244,63,94,.9)", label: "OB entry" });
      if (layers.sdSetups) {
        for (const st of zn.setups) {
          const start = toTime(st.entry_ts), stop = toTime(data.candles[st.outcome_index ?? Math.min(st.entry_index + 10, lastIdx)].ts);
          z.push({ from: start, to: stop, top: Math.max(st.entry, st.stop), bottom: Math.min(st.entry, st.stop), fill: "rgba(220,38,38,.16)", border: "rgba(220,38,38,.5)" });
          if (st.target !== null) z.push({ from: start, to: stop, top: Math.max(st.entry, st.target), bottom: Math.min(st.entry, st.target),
            fill: "rgba(22,163,74,.13)", border: "rgba(22,163,74,.5)", label: st.rr !== null ? `1:${st.rr.toFixed(1)}${st.meets_rr ? " ✓" : ""}` : undefined });
          m.push({ time: start, position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown", color: bull ? UP : DOWN, size: 0.9,
            text: `${bull ? "Long" : "Short"} (${st.confirmation === "rejection candle" ? "rejection" : st.confirmation === "close back out" ? "close out" : "iCHoCH"})` });
        }
      }
    }
    // confluence grade at each confirmed zone entry.
    if (layers.cfGrades) {
      for (const cf of data.confluence.setups) {
        const strong = cf.grade === "A" || cf.grade === "B";
        if (!strong && !layers.cfAll) continue;
        const bull = cf.direction === "bullish";
        m.push({ time: toTime(cf.entry_ts), position: bull ? "belowBar" : "aboveBar", shape: "circle",
          color: cf.grade === "A" ? "#facc15" : cf.grade === "B" ? "#a3e635" : "#8b95a7", size: strong ? 0.9 : 0.5,
          text: `${cf.grade} ${cf.met}/${cf.applicable}${cf.meets_rr ? " 1:3✓" : ""}` });
      }
    }
    // NSE session ranges and range sweep setups (intraday only).
    const ss = data.sessions;
    const b: Band[] = [];
    if (ss.available && layers.sessions) {
      const segFill: Partial<Record<string, string>> = { opening: "rgba(245,158,11,.07)", lull: "rgba(148,163,184,.07)", closing: "rgba(167,139,250,.07)" };
      const segLabel: Record<string, string> = { opening: "Open", lull: "Lull", closing: "Close", morning: "", afternoon: "" };
      let run = 0;
      for (let k = 1; k <= data.candles.length; k++) {
        const key = ss.candle_segments[run];
        const sameDay = k < data.candles.length && data.candles[k].ts.slice(0, 10) === data.candles[run].ts.slice(0, 10);
        if (k < data.candles.length && ss.candle_segments[k] === key && sameDay) continue;
        if (key && segFill[key]) b.push({ from: toTime(data.candles[run].ts), to: toTime(data.candles[k - 1].ts), fill: segFill[key]!, label: segLabel[key] });
        run = k;
      }
    }
    bands.current!.setBands(b);
    if (ss.available) {
      for (const r of ss.ranges) {
        const from = toTime(data.candles[r.kind === "opening_range" ? r.start_index : r.start_index].ts), to = toTime(data.candles[r.end_index].ts);
        if (r.kind === "opening_range" && layers.openingRange) {
          z.push({ from, to: toTime(data.candles[r.known_index - 1].ts), top: r.high, bottom: r.low, fill: "rgba(245,158,11,.14)", border: "rgba(245,158,11,.8)", label: "OR" });
          for (const [lvl, lab] of [[r.high, "ORH"], [r.low, "ORL"]] as const)
            z.push({ from: toTime(data.candles[r.known_index].ts), to, top: lvl, bottom: lvl, fill: "transparent", border: "rgba(245,158,11,.6)", label: lab });
        }
        if (r.kind === "prev_day" && layers.prevDay) {
          for (const [lvl, lab] of [[r.high, "PDH"], [r.low, "PDL"]] as const)
            z.push({ from, to, top: lvl, bottom: lvl, fill: "transparent", border: "rgba(226,232,240,.55)", label: lab });
        }
      }
      if (layers.sweepSetups) {
        for (const st of ss.setups) {
          const bull = st.direction === "bullish";
          const end = toTime(data.candles[st.outcome_index ?? Math.min(st.entry_index + 12, lastIdx)].ts), start = toTime(st.entry_ts);
          z.push({ from: start, to: end, top: Math.max(st.entry, st.stop), bottom: Math.min(st.entry, st.stop), fill: "rgba(220,38,38,.16)", border: "rgba(220,38,38,.5)" });
          z.push({ from: start, to: end, top: Math.max(st.entry, st.target), bottom: Math.min(st.entry, st.target), fill: "rgba(22,163,74,.14)", border: "rgba(22,163,74,.5)",
            label: `1:${st.rr.toFixed(1)}${st.meets_rr ? " ✓" : ""}` });
          m.push({ time: toTime(st.sweep_ts), position: bull ? "belowBar" : "aboveBar", shape: "circle", color: "#f59e0b", size: 0.6,
            text: `${st.range_kind === "opening_range" ? "OR" : "PD"}${st.side === "high" ? "H" : "L"} sweep` });
          m.push({ time: start, position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown", color: bull ? UP : DOWN, size: 1,
            text: `${bull ? "Long" : "Short"} ${({ target: "→ target", stopped: "→ stop", end_of_day: "→ EOD", open: "" })[st.outcome]}` });
        }
      }
    }
    // breaker (BB) / mitigation (MB) blocks: the old OB box from the break to invalidation, faded when depleted.
    if (layers.breakers) {
      for (const b of data.breakers.breakers) {
        if (b.status === "invalidated" && !layers.usedOrderBlocks) continue;
        const bull = b.direction === "bullish";
        const end = toTime(data.candles[b.invalidated_index ?? lastIdx].ts);
        const a = b.status === "depleted" || b.status === "invalidated" || !b.displacement ? 0.45 : 1;
        const col = bull ? `22,163,74` : `220,38,38`;
        z.push({ from: toTime(data.candles[b.break_index].ts), to: end, top: b.top, bottom: b.bottom, fill: `rgba(${col},${0.12 * a})`, border: `rgba(${col},${0.9 * a})`,
          label: `${b.kind === "breaker" ? "BB" : "MB"}${bull ? "+" : "−"}${b.displacement ? "" : " weak"}${b.touches.length ? ` ×${b.touches.length}` : ""}` });
        for (const s of b.setups) {
          if (s.verdict === "pass") continue;
          m.push({ time: toTime(s.entry_ts), position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown", color: bull ? UP : DOWN, size: 1,
            text: `${b.kind === "breaker" ? "BB" : "MB"} ${s.grade}${s.size_factor < 1 ? " ½" : ""}` });
        }
      }
    }
    // labelled inducement (IDM n/5), its sweep, and golden-rule entries with stop and target.
    if (layers.inducement) {
      const ind = data.inducement;
      // Only the guard in front of each real zone (the inducement the golden rule waits on), not every labelled low.
      const guards = new Set(ind.setups.map((s) => s.inducement_id).filter(Boolean));
      const rngEnd = new Map(data.premium_discount.ranges.map((r) => [r.id, Math.min(lastIdx, (r.replaced_index ?? r.broken_index ?? lastIdx + 1) - 1)]));
      for (const i of ind.inducements) {
        if (!i.labelled || !guards.has(i.id)) continue;
        const bull = i.direction === "bullish";
        const end = toTime(data.candles[i.swept_index ?? rngEnd.get(i.range_id) ?? lastIdx].ts);
        z.push({ from: toTime(i.ts), to: end, top: i.level, bottom: i.level, fill: "transparent", border: "rgba(244,114,182,.8)", label: `IDM ${i.score}/5` });
        if (i.swept_index !== null)
          m.push({ time: toTime(data.candles[i.swept_index].ts), position: bull ? "belowBar" : "aboveBar", shape: "circle", color: "#f472b6", size: 0.6, text: "IDM swept" });
      }
      for (const s of ind.setups) {
        if (s.state !== "entry" || s.entry_index === null || s.entry === null || s.stop === null) continue;
        const bull = s.direction === "bullish";
        const start = toTime(data.candles[s.entry_index].ts), end = toTime(data.candles[s.outcome_index ?? Math.min(s.entry_index + 15, lastIdx)].ts);
        z.push({ from: start, to: end, top: Math.max(s.entry, s.stop), bottom: Math.min(s.entry, s.stop), fill: "rgba(220,38,38,.16)", border: "rgba(220,38,38,.5)" });
        if (s.target !== null) z.push({ from: start, to: end, top: Math.max(s.entry, s.target), bottom: Math.min(s.entry, s.target), fill: "rgba(22,163,74,.14)", border: "rgba(22,163,74,.5)", label: `1:${s.rr?.toFixed(1)}${s.meets_rr ? " ✓" : ""}` });
        m.push({ time: start, position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown", color: "#f472b6", size: 1, text: "IDM entry" });
      }
    }
    // each taken key level, its verdict, and the retest / reversal entry (never on the break candle).
    if (layers.breaks) {
      const tag = { sweep: "Sweep", breakout: "Breakout", mixed: "Mixed: pass", developing: "Break?" } as const;
      for (const b of data.breaks.breaks) {
        const up = b.side === "up";
        const col = b.verdict === "breakout" ? UP : b.verdict === "sweep" ? DOWN : "#94a3b8";
        // Mixed breaks get a plain grey dot (pass); verdicts show how many of the 5 signs agree.
        const score = b.verdict === "breakout" ? ` ${b.acceptance}/5` : b.verdict === "sweep" ? ` ${b.rejection}/5` : "";
        m.push({ time: toTime(b.ts), position: up ? "aboveBar" : "belowBar", shape: b.verdict === "mixed" ? "circle" : "square", color: col,
          size: b.verdict === "mixed" ? 0.4 : 0.7, text: b.verdict === "mixed" ? "" : `${tag[b.verdict]}${score}` });
        const s = b.setup;
        if (!s || s.state !== "entry" || s.entry_index === null || s.entry === null || s.stop === null) continue;
        const bull = s.direction === "bullish";
        const start = toTime(data.candles[s.entry_index].ts), end = toTime(data.candles[s.outcome_index ?? Math.min(s.entry_index + 15, lastIdx)].ts);
        z.push({ from: start, to: end, top: Math.max(s.entry, s.stop), bottom: Math.min(s.entry, s.stop), fill: "rgba(220,38,38,.16)", border: "rgba(220,38,38,.5)" });
        if (s.target !== null) z.push({ from: start, to: end, top: Math.max(s.entry, s.target), bottom: Math.min(s.entry, s.target), fill: "rgba(22,163,74,.14)", border: "rgba(22,163,74,.5)", label: `1:${s.rr?.toFixed(1)}${s.meets_rr ? " ✓" : ""}` });
        m.push({ time: start, position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown", color: col, size: 1, text: s.kind === "retest" ? "Retest entry" : "Reversal entry" });
      }
    }
    // per week (or day): the open as a line, the accumulation box, the manipulation extreme and the entry.
    if (layers.amd) {
      // Only the last 12 periods, labels only on the latest, so the chart stays readable.
      const recent = data.amd.periods.slice(-12);
      for (const p of recent) {
        if (p.bias === "none") continue;
        const bull = p.bias === "bullish";
        const last = p === recent[recent.length - 1];
        const from = toTime(data.candles[p.start_index].ts), to = toTime(data.candles[p.end_index].ts);
        z.push({ from, to, top: p.open, bottom: p.open, fill: "transparent", border: "rgba(250,204,21,.8)", label: last ? `${data.amd.parent === "1w" ? "Weekly" : "Daily"} open` : undefined });
        z.push({ from, to: toTime(data.candles[p.accum_end].ts), top: p.accum_high, bottom: p.accum_low, fill: "rgba(148,163,184,.12)", border: "rgba(148,163,184,.5)", label: last ? "Accumulation" : undefined });
        if (p.manipulation_index !== null && p.state !== "invalidated")
          m.push({ time: toTime(data.candles[p.manipulation_index].ts), position: bull ? "belowBar" : "aboveBar", shape: "circle", color: "#facc15", size: 0.6, text: "M" });
        if (p.state === "entry" && p.entry_index !== null && p.entry !== null && p.stop !== null) {
          const start = toTime(data.candles[p.entry_index].ts), end = toTime(data.candles[p.outcome_index ?? Math.min(p.entry_index + 10, lastIdx)].ts);
          z.push({ from: start, to: end, top: Math.max(p.entry, p.stop), bottom: Math.min(p.entry, p.stop), fill: "rgba(220,38,38,.16)", border: "rgba(220,38,38,.5)" });
          if (p.target !== null) z.push({ from: start, to: end, top: Math.max(p.entry, p.target), bottom: Math.min(p.entry, p.target), fill: "rgba(22,163,74,.14)", border: "rgba(22,163,74,.5)", label: `1:${p.rr?.toFixed(1)}${p.meets_rr ? " ✓" : ""}` });
          m.push({ time: start, position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown", color: "#facc15", size: 1, text: "AMD entry (D)" });
        }
      }
    }
    // the 62-79% zone of the latest qualifying legs (last 4), 70.5% line, entry with T1 and final target.
    if (layers.ote) {
      const recent = data.ote.setups.filter((s) => s.state !== "against_bias").slice(-4);
      for (const s of recent) {
        const bull = s.direction === "bullish";
        const last = s === recent[recent.length - 1];
        const from = toTime(data.candles[s.end_index].ts);
        const to = toTime(data.candles[Math.min(lastIdx, Math.max(s.end_index + 15, s.outcome_index ?? 0))].ts);
        z.push({ from, to, top: s.zone[1], bottom: s.zone[0], fill: "rgba(56,189,248,.13)", border: "rgba(56,189,248,.6)", label: last ? `OTE 62–79% (${s.factor_count} conf.)` : undefined });
        z.push({ from, to, top: s.levels["70.5"], bottom: s.levels["70.5"], fill: "transparent", border: "rgba(56,189,248,1)", label: last ? "70.5%" : undefined });
        m.push({ time: toTime(data.candles[s.origin_index].ts), position: bull ? "belowBar" : "aboveBar", shape: "circle", color: "#38bdf8", size: 0.5, text: last ? "OTE origin" : "" });
        if (s.state === "entry" && s.entry_index !== null && s.entry !== null) {
          const start = toTime(data.candles[s.entry_index].ts), end = toTime(data.candles[s.outcome_index ?? Math.min(s.entry_index + 15, lastIdx)].ts);
          const goal = s.final ?? s.t1;
          z.push({ from: start, to: end, top: Math.max(s.entry, s.stop), bottom: Math.min(s.entry, s.stop), fill: "rgba(220,38,38,.16)", border: "rgba(220,38,38,.5)" });
          z.push({ from: start, to: end, top: Math.max(s.entry, goal), bottom: Math.min(s.entry, goal), fill: "rgba(22,163,74,.14)", border: "rgba(22,163,74,.5)", label: `T1 ${s.r_t1?.toFixed(1)}R${s.r_final !== null ? ` · final ${s.r_final.toFixed(1)}R` : ""}` });
          m.push({ time: start, position: bull ? "belowBar" : "aboveBar", shape: bull ? "arrowUp" : "arrowDown", color: "#38bdf8", size: 1, text: "OTE entry" });
        }
      }
    }
    // Ranked external liquidity around the price: a few untaken levels per side, labelled with what they are.
    if (layers.keyLevels && data.key_levels?.length) {
      const from = toTime(data.candles[Math.max(0, lastIdx - 30)].ts), to = toTime(data.candles[lastIdx].ts);
      for (const k of data.key_levels) {
        const col = k.side === "buy_side" ? BSL : SSL;
        z.push({ from, to, top: k.price, bottom: k.price, fill: "transparent", border: col, label: `${k.tag} ${px(k.price)}`, extend: true });
      }
    }
    // The live call, and only that: what was swept, where to buy, the stop, T1, stepping stones and the final target.
    const plan = layers.plan ? liveSetup(data) : null;
    if (plan) {
      const o = data.ote.setups.find((x) => x.id === plan.ote_id);
      const startIdx = o ? o.end_index : plan.sweep_index;
      const from = toTime(data.candles[Math.min(startIdx, lastIdx)].ts), to = toTime(data.candles[lastIdx].ts);
      const ref = plan.entry ?? plan.limit_entry;
      const risk = ref != null && plan.stop != null ? ref - plan.stop : null;
      const rOf = (p: number) => (risk && ref != null && risk > 0 ? `, ${((p - ref) / risk).toFixed(1)}R` : "");
      const swept = plan.levels.find((l) => l.name === "swept level")?.price;
      if (swept != null) {
        const a = toTime(data.candles[Math.max(0, plan.sweep_index - 12)].ts), b = toTime(data.candles[Math.min(lastIdx, plan.sweep_index + 2)].ts);
        z.push({ from: a, to: b, top: swept, bottom: swept, fill: "transparent", border: AMBER });
        m.push({ time: toTime(data.candles[plan.sweep_index].ts), position: "belowBar", shape: "arrowUp", color: AMBER, size: 1,
          text: plan.swept_tag ? `Swept ${/^[A-Z]{2,}/.test(plan.swept_tag) ? plan.swept_tag : plan.swept_tag.toLowerCase()}` : "Swept" });
      }
      const line = (p: number, color: string, label: string, extra: Partial<Zone> = {}) =>
        z.push({ from, to, top: p, bottom: p, fill: "transparent", border: color, label, extend: true, ...extra });
      if (plan.zone) z.push({ from, to, top: plan.zone[1], bottom: plan.zone[0], fill: CHART.accent + "1f", border: "transparent", extend: true });
      if (ref != null) line(ref, ACCENT, `${plan.entry != null ? "Entry" : "Buy"} ${px(ref)}`);
      if (plan.stop != null) line(plan.stop, DOWN, `Stop ${px(plan.stop)}`);
      if (plan.t1 != null && plan.final != null && plan.final !== plan.t1) line(plan.t1, UP, `T1 ${px(plan.t1)}${rOf(plan.t1)}`);
      for (const st of plan.steps ?? []) line(st.price, MUTED, `${st.tag} ${px(st.price)}`);
      const goal = plan.final ?? plan.t1;
      if (goal != null) {
        line(goal, UP, `Target ${px(goal)}${rOf(goal)}`, { width: 2, bold: true, sub: plan.final_tag ?? undefined });
        priceLines.current.push(candles.current!.createPriceLine({ price: goal, color: UP, lineVisible: false, axisLabelVisible: true, title: "" }));
      }
      if (plan.stop != null) priceLines.current.push(candles.current!.createPriceLine({ price: plan.stop, color: DOWN, lineVisible: false, axisLabelVisible: true, title: "" }));
    }
    // premium (upper half) / discount (lower half) of the impulse leg that broke structure; only 0 / 50 / 100.
    if (layers.premiumDiscount || layers.pastRanges) {
      for (const r of data.premium_discount.ranges) {
        const isCur = data.premium_discount.current?.id === r.id;
        if (isCur ? !layers.premiumDiscount : !layers.pastRanges) continue;
        const endI = Math.min(lastIdx, (r.replaced_index ?? r.broken_index ?? lastIdx));
        const from = toTime(data.candles[r.start_index].ts), to = toTime(data.candles[endI].ts);
        const a = isCur ? 1 : 0.5;
        z.push({ from, to, top: r.high, bottom: r.equilibrium, fill: `rgba(220,38,38,${0.1 * a})`, border: `rgba(220,38,38,${0.35 * a})`, label: isCur ? "Premium" : undefined });
        z.push({ from, to, top: r.equilibrium, bottom: r.low, fill: `rgba(22,163,74,${0.1 * a})`, border: `rgba(22,163,74,${0.35 * a})`, label: isCur ? "Discount" : undefined });
        z.push({ from, to, top: r.equilibrium, bottom: r.equilibrium, fill: "transparent", border: `rgba(226,232,240,${0.7 * a})`, label: isCur ? `EQ 50% ${r.equilibrium.toFixed(2)}` : undefined });
      }
    }
    m.sort((a, b) => (a.time as number) - (b.time as number));
    if (extraMarkers) { m.push(...extraMarkers); m.sort((a, b) => (a.time as number) - (b.time as number)); }
    markers.current!.setMarkers(m);
    zones.current!.setZones(extraZones ? [...z, ...extraZones] : z);
    if (layers.roundNumbers) {
      for (const r of data.liquidity.round_levels) {
        priceLines.current.push(candles.current!.createPriceLine({
          price: r.price, color: "#94a3b8", lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true,
          title: `₹${r.price.toLocaleString("en-IN")}`,
        }));
      }
    }
    if (layers.externalEvents) addLines(data.external, false);
    if (layers.internalEvents) addLines(data.internal, true);
  }, [data, layers, selected, extraZones, extraMarkers]);

  return <div ref={box} style={{ height }} />;
}
