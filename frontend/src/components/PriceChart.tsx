// Line / area chart (equity curves, closes) on Lightweight Charts, the same canvas engine as the price charts.
import { useEffect, useRef } from "react";
import { AreaSeries, ColorType, createChart, type IChartApi, type ISeriesApi } from "lightweight-charts";
import { toTime } from "./StructureChart";
import { CHART } from "./chartTheme";

interface Props { data: { ts: string; value: number }[]; label: string; color?: string; height?: number }

export default function PriceChart({ data, label, color = CHART.accent, height = 320 }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<ISeriesApi<"Area"> | null>(null);

  useEffect(() => {
    const c = createChart(box.current!, {
      height, autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: CHART.text, fontFamily: CHART.font, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: CHART.grid } },
      rightPriceScale: { borderColor: CHART.grid },
      timeScale: { borderColor: CHART.grid },
      localization: { priceFormatter: (p: number) => p.toLocaleString("en-IN", { maximumFractionDigits: 2 }) },
    });
    series.current = c.addSeries(AreaSeries, {
      lineColor: color, lineWidth: 2, topColor: `${color}33`, bottomColor: `${color}00`, title: label, priceLineVisible: false,
    });
    chart.current = c;
    return () => { c.remove(); chart.current = series.current = null; };
  }, [height, color, label]);

  useEffect(() => {
    // Time must be strictly increasing: drop duplicate timestamps (keep the last value).
    const byTime = new Map<number, number>();
    for (const d of data) byTime.set(toTime(d.ts) as number, d.value);
    series.current?.setData([...byTime].sort((a, b) => a[0] - b[0]).map(([time, value]) => ({ time: time as never, value })));
    chart.current?.timeScale().fitContent();
  }, [data, height, color, label]);

  return <div ref={box} style={{ height }} />;
}
