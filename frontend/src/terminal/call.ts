// The call for the open stock in one tag and one line: the same words in the call panel and on the chart.
import type { Buys, BuyOrder } from "../types";
import type { ScanRow } from "./scanner";

export type Action = "buy" | "wait" | "none";
export interface Call { action: Action; tag: string; say: string; order: BuyOrder | null }
export const TAG_TONE: Record<Action, string> = {
  buy: "border-bull/40 bg-bull-tint text-bull", wait: "border-warn/40 bg-warn-tint text-warn", none: "border-hairline bg-elevated text-fg-2",
};

export const price = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const dayOf = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

// null while the buys of the scan are still loading.
export function readCall(row: ScanRow, buys: Buys | null): Call | null {
  if (row.buy) {
    if (!buys) return null;
    const o = buys.orders.find((x) => x.symbol === row.symbol) ?? null;
    if (o && (o.state === "buy" || o.state === "login"))
      return { action: "buy", tag: "Buy at the open", order: o, say: `Buy at the market open on ${dayOf(o.session)}, then set the stop-loss on Kite. Skip it if it opens at or under ${price(o.stop)} or above ${price(o.highest)}.` };
    if (o?.state === "spare") return { action: "wait", tag: "Spare", order: o, say: o.why };
    if (o) return { action: "none", tag: o.state === "over" ? "Too late" : o.state === "held" ? "Held" : "Don't buy", order: o, say: o.why };
  }
  return { action: row.list === "radar" ? "wait" : "none", tag: row.list === "radar" ? "Wait" : "No trade", order: null, say: row.reason };
}
