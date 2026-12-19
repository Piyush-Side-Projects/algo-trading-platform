// Draws shaded price zones (order blocks) on a Lightweight Charts series as a series primitive.
import type {
  IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, SeriesAttachedParameter,
  SeriesType, Time,
} from "lightweight-charts";

export interface Zone { from: Time; to: Time; top: number; bottom: number; fill: string; border: string; label?: string }

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

export class ZonesPrimitive implements ISeriesPrimitive<Time> {
  private zones: Zone[] = [];
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private requestUpdate: (() => void) | null = null;
  private readonly view: IPrimitivePaneView;

  constructor() {
    const renderer: IPrimitivePaneRenderer = { draw: (t) => this.draw(t) };
    this.view = { renderer: () => renderer, zOrder: () => "bottom" };
  }

  attached(p: SeriesAttachedParameter<Time>) {
    this.chart = p.chart;
    this.series = p.series;
    this.requestUpdate = p.requestUpdate;
  }

  detached() { this.chart = this.series = this.requestUpdate = null; }

  paneViews() { return [this.view]; }

  setZones(z: Zone[]) { this.zones = z; this.requestUpdate?.(); }

  private draw(target: Target) {
    const chart = this.chart, series = this.series;
    if (!chart || !series) return;
    target.useMediaCoordinateSpace(({ context: ctx }) => {
      const ts = chart.timeScale();
      for (const z of this.zones) {
        const x1 = ts.timeToCoordinate(z.from), x2 = ts.timeToCoordinate(z.to);
        const y1 = series.priceToCoordinate(z.top), y2 = series.priceToCoordinate(z.bottom);
        if (x1 === null || x2 === null || y1 === null || y2 === null) continue;
        const x = Math.min(x1, x2), w = Math.max(2, Math.abs(x2 - x1)), y = Math.min(y1, y2), h = Math.max(1, Math.abs(y2 - y1));
        ctx.fillStyle = z.fill;
        ctx.fillRect(x, y, w, h);
        ctx.strokeStyle = z.border;
        ctx.lineWidth = 1;
        ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
        if (z.label) {
          ctx.fillStyle = z.border;
          ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
          ctx.fillText(z.label, x + 4, y + 12);
        }
      }
    });
  }
}
