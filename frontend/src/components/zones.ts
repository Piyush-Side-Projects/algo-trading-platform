// Draws shaded price zones (order blocks) on a Lightweight Charts series as a series primitive.
import type {
  IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, SeriesAttachedParameter,
  SeriesType, Time,
} from "lightweight-charts";

// extend: run to the right edge of the pane (into the blank space after the last candle), with the label there,
// right-aligned; labels at the edge are nudged apart so close levels stay readable. width: border width in px
// (2 marks the one line that matters, the final target); bold / sub for its label and a second, smaller line.
export interface Zone {
  from: Time; to: Time; top: number; bottom: number; fill: string; border: string; label?: string;
  extend?: boolean; width?: number; bold?: boolean; sub?: string;
}

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

export class ZonesPrimitive implements ISeriesPrimitive<Time> {
  private zones: Zone[] = [];
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private requestUpdate: (() => void) | null = null;
  private readonly view: IPrimitivePaneView;
  labelBg = "transparent"; // edge labels sit on a chip of the chart background so lines under them don't cut the text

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
    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const ts = chart.timeScale();
      const edge: { y: number; z: Zone }[] = [];
      for (const z of this.zones) {
        const x1 = ts.timeToCoordinate(z.from);
        const x2 = z.extend ? mediaSize.width : ts.timeToCoordinate(z.to);
        const y1 = series.priceToCoordinate(z.top), y2 = series.priceToCoordinate(z.bottom);
        if (x1 === null || x2 === null || y1 === null || y2 === null) continue;
        const x = Math.min(x1, x2), w = Math.max(2, Math.abs(x2 - x1)), y = Math.min(y1, y2), h = Math.max(1, Math.abs(y2 - y1));
        ctx.fillStyle = z.fill;
        ctx.fillRect(x, y, w, h);
        ctx.strokeStyle = z.border;
        ctx.lineWidth = z.width ?? 1;
        ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
        if (z.label && z.extend) edge.push({ y, z });
        else if (z.label) {
          ctx.fillStyle = z.border;
          ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
          ctx.fillText(z.label, x + 4, y + 12);
        }
      }
      // Edge labels sit just above their line; walk top to bottom and push each below the one before if they'd touch.
      edge.sort((a, b) => a.y - b.y);
      let floor = -Infinity;
      ctx.textAlign = "right";
      for (const { y, z } of edge) {
        const lines = z.sub ? 2 : 1;
        const top = Math.max(y - 4 - 12 * lines, floor);
        const main = `${z.bold ? "600 11px" : "10px"} 'JetBrains Mono', ui-monospace, monospace`, small = "10px 'JetBrains Mono', ui-monospace, monospace";
        ctx.font = main;
        let w = ctx.measureText(z.label!).width;
        if (z.sub) { ctx.font = small; w = Math.max(w, ctx.measureText(z.sub).width); }
        ctx.fillStyle = this.labelBg;
        ctx.fillRect(mediaSize.width - w - 9, top, w + 6, 12 * lines + 1);
        ctx.fillStyle = z.border;
        ctx.font = main;
        ctx.fillText(z.label!, mediaSize.width - 6, top + 10);
        if (z.sub) {
          ctx.font = small;
          ctx.fillText(z.sub, mediaSize.width - 6, top + 22);
        }
        floor = top + 12 * lines + 2;
      }
      ctx.textAlign = "left";
    });
  }
}
