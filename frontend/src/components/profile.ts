// Volume profile (video 14) for the candles on screen, drawn as horizontal bars on the right of the price pane.
// Approximated from OHLCV: each candle's volume is spread evenly across its high-low range (no tick data).
// Same method as backend/app/analysis/volume.py `volume_profile`, recomputed here as the user scrolls.
import type {
  IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, SeriesAttachedParameter,
  SeriesType, Time,
} from "lightweight-charts";
import type { Candle, ProfileRow } from "../types";

export interface ProfileSettings { bins: number; hvn: number; lvn: number }

export function computeProfile(candles: Candle[], from: number, to: number, s: ProfileSettings) {
  const sub = candles.slice(Math.max(0, from), Math.min(candles.length - 1, to) + 1);
  if (!sub.length) return { rows: [] as ProfileRow[], poc: null as number | null };
  const lo = Math.min(...sub.map((c) => c.low)), hi = Math.max(...sub.map((c) => c.high));
  const n = Math.max(1, s.bins);
  if (hi <= lo) return { rows: [{ low: lo, high: hi, volume: sub.reduce((a, c) => a + c.volume, 0), node: "normal" as const }], poc: lo };
  const step = (hi - lo) / n, vol = new Array<number>(n).fill(0);
  for (const c of sub) {
    if (c.high <= c.low) { vol[Math.min(n - 1, Math.floor((c.low - lo) / step))] += c.volume; continue; }
    const a = Math.max(0, Math.floor((c.low - lo) / step)), b = Math.min(n - 1, Math.floor((c.high - lo) / step));
    for (let k = a; k <= b; k++) {
      const overlap = Math.min(c.high, lo + (k + 1) * step) - Math.max(c.low, lo + k * step);
      if (overlap > 0) vol[k] += (c.volume * overlap) / (c.high - c.low);
    }
  }
  const mean = vol.reduce((a, v) => a + v, 0) / n;
  const rows: ProfileRow[] = vol.map((v, k) => ({
    low: lo + k * step, high: lo + (k + 1) * step, volume: v,
    node: mean && v >= s.hvn * mean ? "hvn" : v <= s.lvn * mean ? "lvn" : "normal",
  }));
  const top = vol.indexOf(Math.max(...vol));
  return { rows, poc: lo + (top + 0.5) * step };
}

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];
const FILL = { hvn: "rgba(250,204,21,.45)", lvn: "rgba(148,163,184,.12)", normal: "rgba(148,163,184,.25)" };

export class ProfilePrimitive implements ISeriesPrimitive<Time> {
  private candles: Candle[] = [];
  private settings: ProfileSettings = { bins: 24, hvn: 1.5, lvn: 0.5 };
  private visible = false;
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private requestUpdate: (() => void) | null = null;
  private readonly view: IPrimitivePaneView;

  constructor() {
    const renderer: IPrimitivePaneRenderer = { draw: (t) => this.draw(t) };
    this.view = { renderer: () => renderer, zOrder: () => "bottom" };
  }

  attached(p: SeriesAttachedParameter<Time>) {
    this.chart = p.chart; this.series = p.series; this.requestUpdate = p.requestUpdate;
    p.chart.timeScale().subscribeVisibleLogicalRangeChange(this.onRange);
  }

  detached() {
    this.chart?.timeScale().unsubscribeVisibleLogicalRangeChange(this.onRange);
    this.chart = this.series = this.requestUpdate = null;
  }

  private onRange = () => this.requestUpdate?.();

  paneViews() { return [this.view]; }

  set(candles: Candle[], settings: ProfileSettings, visible: boolean) {
    this.candles = candles; this.settings = settings; this.visible = visible; this.requestUpdate?.();
  }

  private draw(target: Target) {
    const chart = this.chart, series = this.series;
    if (!chart || !series || !this.visible || !this.candles.length) return;
    const r = chart.timeScale().getVisibleLogicalRange();
    if (!r) return;
    const { rows, poc } = computeProfile(this.candles, Math.ceil(r.from), Math.floor(r.to), this.settings);
    const max = Math.max(...rows.map((x) => x.volume), 0);
    if (!max) return;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const maxW = mediaSize.width * 0.22, right = mediaSize.width;
      for (const row of rows) {
        const y1 = series.priceToCoordinate(row.high), y2 = series.priceToCoordinate(row.low);
        if (y1 === null || y2 === null) continue;
        const w = (row.volume / max) * maxW, h = Math.max(1, Math.abs(y2 - y1) - 1);
        ctx.fillStyle = FILL[row.node];
        ctx.fillRect(right - w, Math.min(y1, y2), w, h);
      }
      if (poc !== null) {
        const y = series.priceToCoordinate(poc);
        if (y !== null) {
          ctx.strokeStyle = "rgba(250,204,21,.8)"; ctx.setLineDash([4, 3]); ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(right - maxW, y); ctx.lineTo(right, y); ctx.stroke(); ctx.setLineDash([]);
          ctx.fillStyle = "rgba(250,204,21,.9)"; ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
          ctx.fillText("POC", right - maxW, y - 3);
        }
      }
    });
  }
}
