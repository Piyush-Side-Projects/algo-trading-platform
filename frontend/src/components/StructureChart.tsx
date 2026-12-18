// Candlestick chart drawn with TradingView's open-source Lightweight Charts library.
// Every marking (swings, BOS/CHoCH, candle types) comes from our own backend analysis.
import { useEffect, useRef } from "react";
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type SeriesMarker, type Time, type UTCTimestamp,
} from "lightweight-charts";
import type { AnalysisResult, Pattern, StructureResult } from "../types";

export interface Layers {
  externalSwings: boolean;
  externalEvents: boolean;
  internalSwings: boolean;
  internalEvents: boolean;
  realignments: boolean;
  patterns: Record<Pattern, boolean>;
  volume: boolean;
}

export const PATTERN_INFO: Record<Pattern, { label: string; short: string }> = {
  bullish_marubozu: { label: "Bullish marubozu", short: "M" },
  bearish_marubozu: { label: "Bearish marubozu", short: "M" },
  doji: { label: "Doji", short: "D" },
  hammer: { label: "Hammer", short: "H" },
  inverted_hammer: { label: "Inverted hammer", short: "IH" },
  bullish_engulfing: { label: "Bullish engulfing", short: "E" },
  bearish_engulfing: { label: "Bearish engulfing", short: "E" },
};

const UP = "#22c55e", DOWN = "#ef4444", MUTED = "#8b95a7", ACCENT = "#3b82f6", AMBER = "#f59e0b", PURPLE = "#a78bfa";
const IST_OFFSET = 5.5 * 3600; // Lightweight Charts shows UTC; shift so axis labels read in IST.

export const toTime = (ts: string) => (Math.floor(Date.parse(ts) / 1000) + IST_OFFSET) as UTCTimestamp;

const bullishPattern = (p: Pattern) => p.startsWith("bullish") || p === "hammer";
const bearishPattern = (p: Pattern) => p.startsWith("bearish") || p === "inverted_hammer";

function structureMarkers(s: StructureResult, swings: boolean, events: boolean, internal: boolean): SeriesMarker<Time>[] {
  const out: SeriesMarker<Time>[] = [];
  if (swings) {
    for (const sw of s.swings) {
      const good = sw.label === "HH" || sw.label === "HL";
      const bad = sw.label === "LH" || sw.label === "LL";
      out.push({
        time: toTime(sw.ts), position: sw.kind === "high" ? "aboveBar" : "belowBar", shape: "circle",
        color: internal ? PURPLE : good ? UP : bad ? DOWN : MUTED, size: internal ? 0.4 : 0.6,
        text: internal ? undefined : sw.label ?? (sw.kind === "high" ? "SH" : "SL"),
      });
    }
  }
  if (events) {
    for (const e of s.events) {
      const tag = `${internal ? "i" : ""}${e.kind}${e.kind === "CHoCH" ? (e.confirmed_reversal ? " ✓" : ` ${e.choch_count}`) : ""}`;
      out.push({
        time: toTime(e.ts), position: e.direction === "bullish" ? "aboveBar" : "belowBar",
        shape: e.direction === "bullish" ? "arrowUp" : "arrowDown",
        color: e.kind === "BOS" ? (internal ? PURPLE : ACCENT) : AMBER, text: tag, size: internal ? 0.6 : 1,
      });
    }
  }
  return out;
}

interface Props {
  data: AnalysisResult;
  layers: Layers;
  selected: number | null;
  onHover: (index: number | null) => void;
  onSelect: (index: number) => void;
  height?: number;
}

export default function StructureChart({ data, layers, selected, onHover, onSelect, height = 520 }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const candles = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volume = useRef<ISeriesApi<"Histogram"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const lines = useRef<ISeriesApi<"Line">[]>([]);
  const indexByTime = useRef(new Map<number, number>());
  const handlers = useRef({ onHover, onSelect });
  handlers.current = { onHover, onSelect };

  // Create the chart once.
  useEffect(() => {
    const c = createChart(box.current!, {
      height, autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: MUTED, attributionLogo: true },
      grid: { vertLines: { color: "#1f2937" }, horzLines: { color: "#1f2937" } },
      rightPriceScale: { borderColor: "#1f2937" },
      timeScale: { borderColor: "#1f2937", timeVisible: true, secondsVisible: false },
      crosshair: { mode: CrosshairMode.Normal },
    });
    candles.current = c.addSeries(CandlestickSeries, {
      upColor: UP, downColor: DOWN, borderUpColor: UP, borderDownColor: DOWN, wickUpColor: UP, wickDownColor: DOWN,
    });
    volume.current = c.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } });
    markers.current = createSeriesMarkers(candles.current, []);
    const idx = (t: Time | undefined) => (t === undefined ? null : indexByTime.current.get(t as number) ?? null);
    c.subscribeCrosshairMove((p) => handlers.current.onHover(idx(p.time)));
    c.subscribeClick((p) => { const i = idx(p.time); if (i !== null) handlers.current.onSelect(i); });
    chart.current = c;
    return () => { c.remove(); chart.current = null; lines.current = []; };
  }, [height]);

  // Price + volume data.
  useEffect(() => {
    indexByTime.current = new Map(data.candles.map((k, i) => [toTime(k.ts) as number, i]));
    candles.current!.setData(data.candles.map((k) => ({ time: toTime(k.ts), open: k.open, high: k.high, low: k.low, close: k.close })));
    volume.current!.setData(data.candles.map((k) => ({
      time: toTime(k.ts), value: k.volume, color: k.close >= k.open ? "rgba(34,197,94,.35)" : "rgba(239,68,68,.35)",
    })));
    chart.current!.timeScale().fitContent();
  }, [data]);

  useEffect(() => { volume.current!.applyOptions({ visible: layers.volume }); }, [layers.volume]);
  useEffect(() => { chart.current!.applyOptions({ timeScale: { timeVisible: data.interval !== "1d" } }); }, [data.interval]);

  // Markings: markers + one short line per BOS/CHoCH from the broken swing to the breaking candle.
  useEffect(() => {
    const c = chart.current!;
    lines.current.forEach((l) => c.removeSeries(l));
    lines.current = [];

    const m: SeriesMarker<Time>[] = [
      ...structureMarkers(data.external, layers.externalSwings, layers.externalEvents, false),
      ...structureMarkers(data.internal, layers.internalSwings, layers.internalEvents, true),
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
    if (layers.realignments) {
      for (const r of data.realignments) {
        m.push({ time: toTime(r.ts), position: r.direction === "bullish" ? "belowBar" : "aboveBar", shape: "circle", color: AMBER, text: "Realign", size: 0.8 });
      }
    }
    if (selected !== null && data.candles[selected]) {
      m.push({ time: toTime(data.candles[selected].ts), position: "aboveBar", shape: "arrowDown", color: "#ffffff", size: 0.8 });
    }
    m.sort((a, b) => (a.time as number) - (b.time as number));
    markers.current!.setMarkers(m);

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
    if (layers.externalEvents) addLines(data.external, false);
    if (layers.internalEvents) addLines(data.internal, true);
  }, [data, layers, selected]);

  return <div ref={box} style={{ height }} />;
}
