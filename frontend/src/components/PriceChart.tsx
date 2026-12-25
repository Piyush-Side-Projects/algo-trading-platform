// Candlestick chart drawn with TradingView's open-source Lightweight Charts library: candles with today's live one, the
// price lines of the call, and the indicators the live rules read (indicators.ts), each switched on or off by the parent.
import { useEffect, useRef } from "react";
import {
  BaselineSeries, CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, LineType, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { chartColors } from "./chartTheme";
import { LEAD_VOLUME, average, highBefore, usualVolume, type Point } from "./indicators";
import { ZonesPrimitive } from "./zones";
import { fibAt, type YearRange } from "../terminal/plan";
import type { Candle } from "../types";

const IST_OFFSET = 5.5 * 3600; // Lightweight Charts shows UTC; shift so axis labels read in IST.
const toTime = (ts: string) => (Math.floor(Date.parse(ts) / 1000) + IST_OFFSET) as UTCTimestamp;
const px = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const bar = (k: Candle) => ({ time: toTime(k.ts), open: k.open, high: k.high, low: k.low, close: k.close });

// The call to draw (built by terminal/chartCall.ts). A watch line is dashed: not an order.
export interface ChartCallLine { price: number; label: string; sub?: string; tone: "buy" | "stop" | "target" | "watch"; main?: boolean }
export interface ChartCall {
  kind: "position" | "live" | "watch";
  lines: ChartCallLine[];
}

// The stored candles with today's on top: it replaces a stored one of the same time, or follows the last.
export function withToday(candles: Candle[], today: Candle[]): Candle[] {
  if (!today.length || !candles.length) return candles;
  const from = Date.parse(today[0].ts);
  return Date.parse(candles[candles.length - 1].ts) > Date.parse(today[today.length - 1].ts) ? candles
    : [...candles.filter((c) => Date.parse(c.ts) < from), ...today];
}

export interface Shown { volume: boolean; average: number | null; high: boolean; strength: Point[] | null; range: YearRange | null } // average: candles in it; strength: against the Nifty 50
const STRIP = 104; // px, the height of the strength strip

interface Props {
  candles: Candle[]; // from the evening job; a new array resets the view, so keep it stable while prices move
  today: Candle[]; // today's candle, updated in place
  interval: string;
  call: ChartCall | null;
  shown: Shown;
  selected: number | null; // indexes into withToday(candles, today)
  onHover: (index: number | null) => void;
  onSelect: (index: number) => void;
  initialBars: number; // show only the last N candles at first (the rest stays scrollable)
}

export default function PriceChart({ candles, today, interval, call, shown, selected, onHover, onSelect, initialBars }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markers = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const lines = useRef<Record<"average" | "high" | "usual", ISeriesApi<"Line">> | null>(null);
  const volume = useRef<ISeriesApi<"Histogram"> | null>(null);
  const priceLines = useRef<IPriceLine[]>([]);
  const zones = useRef<ZonesPrimitive | null>(null);
  const fair = useRef<ZonesPrimitive | null>(null); // premium and discount, behind everything else
  const colors = useRef(chartColors());
  const indexByTime = useRef(new Map<number, number>());
  const handlers = useRef({ onHover, onSelect });
  handlers.current = { onHover, onSelect };

  // Create the chart once (per theme: the parent remounts it with a new key when the theme changes).
  useEffect(() => {
    const k = (colors.current = chartColors());
    const c = createChart(box.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: k.text, fontFamily: k.font, fontSize: 11, attributionLogo: true, panes: { enableResize: false, separatorColor: k.border } },
      grid: { vertLines: { color: k.grid }, horzLines: { color: k.grid } },
      rightPriceScale: { borderColor: k.border },
      timeScale: { borderColor: k.border, secondsVisible: false },
      crosshair: { mode: CrosshairMode.Normal },
    });
    series.current = c.addSeries(CandlestickSeries, {
      upColor: k.bull, downColor: k.bear, borderUpColor: k.bull, borderDownColor: k.bear, wickUpColor: k.bull, wickDownColor: k.bear,
    });
    volume.current = c.addSeries(HistogramSeries, { priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    const line = (color: string, extra = {}) => c.addSeries(LineSeries, { color, lineWidth: 1, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false, ...extra });
    lines.current = {
      average: line(k.average), high: line(k.warn, { lineType: LineType.WithSteps }),
      usual: line(k.muted, { priceScaleId: "vol" }),
    };
    markers.current = createSeriesMarkers(series.current, []);
    fair.current = new ZonesPrimitive();
    fair.current.labelBg = k.canvas;
    series.current.attachPrimitive(fair.current);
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
  }, [candles, call]);

  // Premium and discount: the 1-year range, its Fibonacci 50% as the fair price, and the 38.2% and 61.8% levels either side.
  useEffect(() => {
    const k = colors.current, r = shown.range;
    if (!r || !candles.length) { fair.current!.setZones([]); return; }
    const first = candles.find((c) => c.ts >= r.from) ?? candles[0];
    const from = toTime(first.ts), to = toTime(candles[candles.length - 1].ts), mid = fibAt(r, 50);
    const band = (bottom: number, top: number, color: string, label: string, at?: "bottom") => ({ from, to, top, bottom, fill: `${color}0f`, border: color, label, at, plain: true });
    const near = (p: number) => call?.lines.some((l) => Math.abs(l.price - p) < (r.high - r.low) * 0.05); // the call's own label stands there
    const line = (pct: number, label: string, main = false) => ({ from, to, top: fibAt(r, pct), bottom: fibAt(r, pct), fill: "transparent", border: main ? k.text : k.muted, label: near(fibAt(r, pct)) ? "" : label, extend: true, dash: !main, fit: main });
    fair.current!.setZones([
      band(mid, r.high, k.warn, "Premium", "bottom"), band(r.low, mid, k.bull, "Discount"),
      line(61.8, `61.8% ${px(fibAt(r, 61.8))}`), line(50, `Fair price ${px(mid)}`, true), line(38.2, `38.2% ${px(fibAt(r, 38.2))}`),
    ]);
  }, [candles, shown.range, call]);

  useEffect(() => {
    const all = withToday(candles, today), k = colors.current, l = lines.current!;
    const put = (line: ISeriesApi<"Line">, points: Point[]) => line.setData(points.map((p) => ({ time: toTime(p.ts), value: p.value })));
    put(l.average, shown.average ? average(all, shown.average) : []);
    put(l.high, shown.high ? highBefore(all) : []);
    series.current!.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: shown.volume ? 0.2 : 0.08 } }); // the candles stand clear of the bars
    const usual = shown.volume ? usualVolume(all) : [];
    put(l.usual, usual.flatMap((v, i) => (v === null ? [] : [{ ts: all[i].ts, value: v }])));
    // Full colour = 1.5x the usual volume or more; pale = less.
    volume.current!.setData(!shown.volume ? [] : all.map((c, i) => ({
      time: toTime(c.ts), value: c.volume,
      color: (c.close >= c.open ? k.bull : k.bear) + (usual[i] && c.volume >= LEAD_VOLUME * usual[i]! ? "d9" : "4d"),
    })));
  }, [candles, today, shown]);

  // Stock against the Nifty 50, in its own strip under the candles: green over the zero line = it made more than the index.
  const strong = shown.strength;
  useEffect(() => {
    const c = chart.current!, k = colors.current;
    if (!strong) return;
    const s = c.addSeries(BaselineSeries, {
      baseValue: { type: "price", price: 0 }, lineWidth: 1, priceLineVisible: false, crosshairMarkerVisible: false,
      topLineColor: k.bull, topFillColor1: `${k.bull}40`, topFillColor2: `${k.bull}40`, bottomLineColor: k.bear, bottomFillColor1: `${k.bear}40`, bottomFillColor2: `${k.bear}40`,
      priceFormat: { type: "custom", minMove: 0.1, formatter: (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(0)}%` },
    }, 1);
    s.setData(strong.map((p) => ({ time: toTime(p.ts), value: p.value })));
    s.priceScale().applyOptions({ scaleMargins: { top: 0.26, bottom: 0.08 } }); // room for the label over the strip
    s.createPriceLine({ price: 0, color: k.muted, lineWidth: 1, lineStyle: LineStyle.Solid, axisLabelVisible: false, title: "" });
    const size = () => c.panes()[1]?.setHeight(STRIP);
    size();
    const watch = new ResizeObserver(() => requestAnimationFrame(size));
    watch.observe(box.current!);
    return () => { watch.disconnect(); if (chart.current === c) c.removeSeries(s); };
  }, [strong]);

  return (
    <div className="relative h-full">
      <div ref={box} className="h-full" />
      {strong && <p className="pointer-events-none absolute left-2 z-10 bg-canvas px-1 text-[11px] text-fg-2" style={{ bottom: STRIP + 8 }}>Against the Nifty 50, over the 3 months before each date</p>}
    </div>
  );
}
