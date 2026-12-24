// Candlestick chart drawn with TradingView's open-source Lightweight Charts library: candles, today's live candle and the
// price lines of the call. Nothing else is drawn on it.
import { useEffect, useRef } from "react";
import {
  CandlestickSeries, ColorType, CrosshairMode, LineSeries, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { chartColors } from "./chartTheme";
import { ZonesPrimitive } from "./zones";
import type { Candle } from "../types";

const IST_OFFSET = 5.5 * 3600; // Lightweight Charts shows UTC; shift so axis labels read in IST.
const toTime = (ts: string) => (Math.floor(Date.parse(ts) / 1000) + IST_OFFSET) as UTCTimestamp;
const bar = (k: Candle) => ({ time: toTime(k.ts), open: k.open, high: k.high, low: k.low, close: k.close });

// The call to draw (built by terminal/chartCall.ts). A watch line is dashed: not an order.
export interface ChartCallLine { price: number; label: string; sub?: string; tone: "buy" | "stop" | "target" | "watch"; main?: boolean }
export interface ChartCall {
  kind: "position" | "live" | "watch";
  lines: ChartCallLine[];
  average?: boolean; // draw the 50-day average the trade is sold under (Daily only)
}

// The stored candles with today's on top: it replaces a stored one of the same time, or follows the last.
export function withToday(candles: Candle[], today: Candle[]): Candle[] {
  if (!today.length || !candles.length) return candles;
  const from = Date.parse(today[0].ts);
  return Date.parse(candles[candles.length - 1].ts) > Date.parse(today[today.length - 1].ts) ? candles
    : [...candles.filter((c) => Date.parse(c.ts) < from), ...today];
}

interface Props {
  candles: Candle[]; // from the evening job; a new array resets the view, so keep it stable while prices move
  today: Candle[]; // today's candle, updated in place
  interval: string;
  call: ChartCall | null;
  selected: number | null; // indexes into withToday(candles, today)
  onHover: (index: number | null) => void;
  onSelect: (index: number) => void;
  initialBars: number; // show only the last N candles at first (the rest stays scrollable)
}

export default function PriceChart({ candles, today, interval, call, selected, onHover, onSelect, initialBars }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const average = useRef<ISeriesApi<"Line"> | null>(null);
  const priceLines = useRef<IPriceLine[]>([]);
  const zones = useRef<ZonesPrimitive | null>(null);
  const colors = useRef(chartColors());
  const indexByTime = useRef(new Map<number, number>());
  const handlers = useRef({ onHover, onSelect });
  handlers.current = { onHover, onSelect };

  // Create the chart once (per theme: the parent remounts it with a new key when the theme changes).
  useEffect(() => {
    const k = (colors.current = chartColors());
    const c = createChart(box.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: k.text, fontFamily: k.font, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { color: k.grid }, horzLines: { color: k.grid } },
      rightPriceScale: { borderColor: k.border },
      timeScale: { borderColor: k.border, secondsVisible: false },
      crosshair: { mode: CrosshairMode.Normal },
    });
    series.current = c.addSeries(CandlestickSeries, {
      upColor: k.bull, downColor: k.bear, borderUpColor: k.bull, borderDownColor: k.bear, wickUpColor: k.bull, wickDownColor: k.bear,
    });
    average.current = c.addSeries(LineSeries, { color: k.text, lineWidth: 1, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false });
    markers.current = createSeriesMarkers(series.current, []);
    zones.current = new ZonesPrimitive();
    zones.current.labelBg = k.canvas;
    series.current.attachPrimitive(zones.current);
    const idx = (t: Time | undefined) => (t === undefined ? null : indexByTime.current.get(t as number) ?? null);
    c.subscribeCrosshairMove((p) => handlers.current.onHover(idx(p.time)));
    c.subscribeClick((p) => { const i = idx(p.time); if (i !== null) handlers.current.onSelect(i); });
    chart.current = c;
    return () => { c.remove(); chart.current = null; priceLines.current = []; };
  }, []);

  const hasCall = !!call;
  useEffect(() => {
    series.current!.setData(candles.map(bar));
    chart.current!.applyOptions({ timeScale: { timeVisible: interval === "4h" } });
    const n = candles.length, shown = Math.min(n, initialBars);
    // With a call on the chart, leave about a fifth of the width blank on the right for its labels.
    chart.current!.timeScale().setVisibleLogicalRange({ from: n - shown, to: n + (hasCall ? Math.round(shown * 0.3) : 2) });
  }, [candles, interval, initialBars, hasCall]);

  // Today's candle moves in place: the zoom and the scroll position stay as he left them. After the effect above, which
  // draws the stored candles afresh.
  useEffect(() => {
    const all = withToday(candles, today);
    indexByTime.current = new Map(all.map((k, i) => [toTime(k.ts) as number, i]));
    const last = series.current!.data().at(-1)?.time as number | undefined;
    if (all !== candles) for (const k of today) if (last === undefined || toTime(k.ts) >= last) series.current!.update(bar(k));
  }, [candles, today, interval, initialBars, hasCall]);

  useEffect(() => {
    const at = selected === null ? undefined : withToday(candles, today)[selected];
    markers.current!.setMarkers(at ? [{ time: toTime(at.ts), position: "aboveBar", shape: "arrowDown", color: colors.current.fg, size: 0.8 }] : []);
  }, [candles, today, selected]);

  // The call: order or open trade in solid lines, a price to watch dashed.
  useEffect(() => {
    const k = colors.current, tone = { buy: k.accent, stop: k.bear, target: k.bull, watch: k.warn };
    priceLines.current.forEach((l) => series.current!.removePriceLine(l));
    priceLines.current = [];
    let sum = 0;
    average.current!.setData(call?.average && interval === "1d" ? candles.flatMap((c, i) => {
      sum += c.close - (i >= 50 ? candles[i - 50].close : 0);
      return i >= 49 ? [{ time: toTime(c.ts), value: sum / 50 }] : [];
    }) : []);
    if (!call || !candles.length) { zones.current!.setZones([]); return; }
    const to = toTime(candles[candles.length - 1].ts), from = toTime(candles[Math.max(0, candles.length - 41)].ts), dash = call.kind === "watch";
    zones.current!.setZones(call.lines.map((l) => ({
      from, to, top: l.price, bottom: l.price, fill: "transparent", border: tone[l.tone], label: l.label, sub: l.sub, extend: true, fit: true, dash,
      ...(l.main ? { width: 2, bold: true } : {}),
    })));
    for (const l of call.lines) {
      if (l.main || l.tone === "stop")
        priceLines.current.push(series.current!.createPriceLine({ price: l.price, color: tone[l.tone], lineVisible: false, axisLabelVisible: true, title: "" }));
    }
  }, [candles, interval, call]);

  return <div ref={box} className="h-full" />;
}
