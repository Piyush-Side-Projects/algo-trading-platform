// Vertical background bands for NSE session segments (video 15), drawn behind the candles.
import type {
  IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesPrimitive, SeriesAttachedParameter, Time,
} from "lightweight-charts";

export interface Band { from: Time; to: Time; fill: string; label?: string; labelColor?: string }

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

export class BandsPrimitive implements ISeriesPrimitive<Time> {
  private bands: Band[] = [];
  private chart: IChartApi | null = null;
  private requestUpdate: (() => void) | null = null;
  private readonly view: IPrimitivePaneView;

  constructor() {
    const renderer: IPrimitivePaneRenderer = { draw: () => {}, drawBackground: (t) => this.draw(t) };
    this.view = { renderer: () => renderer, zOrder: () => "bottom" };
  }

  attached(p: SeriesAttachedParameter<Time>) { this.chart = p.chart; this.requestUpdate = p.requestUpdate; }
  detached() { this.chart = this.requestUpdate = null; }
  paneViews() { return [this.view]; }
  setBands(b: Band[]) { this.bands = b; this.requestUpdate?.(); }

  private draw(target: Target) {
    const chart = this.chart;
    if (!chart || !this.bands.length) return;
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const ts = chart.timeScale();
      const half = ts.options().barSpacing / 2;
      for (const b of this.bands) {
        const x1 = ts.timeToCoordinate(b.from), x2 = ts.timeToCoordinate(b.to);
        if (x1 === null || x2 === null) continue;
        const x = x1 - half, w = x2 - x1 + 2 * half;
        ctx.fillStyle = b.fill;
        ctx.fillRect(x, 0, w, mediaSize.height);
        if (b.label && w > 44) {
          ctx.fillStyle = b.labelColor ?? "rgba(148,163,184,.8)";
          ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
          ctx.fillText(b.label, x + 3, 11);
        }
      }
    });
  }
}
