// Draws shaded price zones (order blocks) on a Lightweight Charts series as a series primitive.
import type {
  AutoscaleInfo, IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, SeriesAttachedParameter,
  SeriesType, Time,
} from "lightweight-charts";

// extend: run to the right edge of the pane (into the blank space after the last candle), with the label there,
// right-aligned; labels at the edge are nudged apart so close levels stay readable. width: border width in px
// (2 marks the one line that matters, the final target); bold / sub for its label and a second, smaller line.
// fit: the price scale stretches to keep it on screen. dash: dashed line (planned, not an order).
export interface Zone {
  from: Time; to: Time; top: number; bottom: number; fill: string; border: string; label?: string;
  extend?: boolean; width?: number; bold?: boolean; sub?: string;
  fit?: boolean; dash?: boolean;
  plain?: boolean; // shading alone, no border
  at?: "bottom"; // an in-chart label at the foot of the zone instead of its top; it stays on screen when the zone starts left of it
}

type Target = Parameters<IPrimitivePaneRenderer["draw"]>[0];

export class ZonesPrimitive implements ISeriesPrimitive<Time> {
  private zones: Zone[] = [];
  private chart: IChartApi | null = null;
  private series: ISeriesApi<SeriesType> | null = null;
  private requestUpdate: (() => void) | null = null;
  private readonly views: IPrimitivePaneView[];
  labelBg = "transparent"; // edge labels sit on a chip of the chart background so lines under them don't cut the text

  constructor() {
    // Two passes: shading (and in-chart zones) behind the candles; lines that run to the edge and their labels above
    // the grid, which would otherwise cut through the text and hide a line sitting on a grid price.
    const view = (edge: boolean, z: "bottom" | "normal"): IPrimitivePaneView => {
      const renderer: IPrimitivePaneRenderer = { draw: (t) => this.draw(t, edge) };
      return { renderer: () => renderer, zOrder: () => z };
    };
    this.views = [view(false, "bottom"), view(true, "normal")];
  }

  attached(p: SeriesAttachedParameter<Time>) {
    this.chart = p.chart;
    this.series = p.series;
    this.requestUpdate = p.requestUpdate;
  }

  detached() { this.chart = this.series = this.requestUpdate = null; }

  paneViews() { return this.views; }

  // Levels above or below the candles on screen (a far target) would otherwise be cut off by the price scale.
  autoscaleInfo(): AutoscaleInfo | null {
    const fit = this.zones.filter((z) => z.fit);
    if (!fit.length) return null;
    return { priceRange: { minValue: Math.min(...fit.map((z) => z.bottom)), maxValue: Math.max(...fit.map((z) => z.top)) } };
  }

  setZones(z: Zone[]) { this.zones = z; this.requestUpdate?.(); }

  private draw(target: Target, edgePass: boolean) {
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
        if (!edgePass) {
          ctx.fillStyle = z.fill;
          ctx.fillRect(x, y, w, h);
        }
        if (z.plain) { // its label sits above the grid, on a chip
          if (!edgePass || !z.label) continue;
          ctx.font = "10px 'JetBrains Mono', ui-monospace, monospace";
          const tx = Math.max(x, 0) + 6, ty = z.at === "bottom" ? y + h - 5 : y + 12;
          ctx.fillStyle = this.labelBg;
          ctx.fillRect(tx - 3, ty - 9, ctx.measureText(z.label).width + 6, 12);
          ctx.fillStyle = z.border;
          ctx.fillText(z.label, tx, ty);
          continue;
        }
        if (edgePass !== !!z.extend) continue;
        ctx.strokeStyle = z.border;
        ctx.lineWidth = z.width ?? 1;
        ctx.setLineDash(z.dash ? [5, 4] : []);
        ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
        ctx.setLineDash([]);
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
