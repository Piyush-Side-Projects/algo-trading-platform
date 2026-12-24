// What the Call overlay draws: the same call the right panel shows, as price levels, on every chart timeframe.
// Held stock: its open trade. A buy for the next open: its price, stop-loss and, for a notice, target. A listed stock: the price it has to be back over, and the top of its buy zone when it is above that.
import type { ChartCall, ChartCallLine } from "../components/PriceChart";
import type { BuyOrder, PositionCall } from "../types";
import { price as px } from "./call";
import { ZONE } from "./plan";
import type { ScanRow } from "./scanner";

const inR = (p: number, ref: number | null, stop: number | null) => (ref != null && stop != null && ref > stop ? `, ${((p - ref) / (ref - stop)).toFixed(1)}R` : "");

function fromPosition(p: PositionCall): ChartCall {
  const lines: ChartCallLine[] = [{ price: p.avg_price, tone: "buy", label: `${p.adopted ? "Taken over" : "Bought"} ${px(p.avg_price)}` }];
  const risk0 = p.initial_stop ?? p.stop;
  if (p.stop != null) lines.push({ price: p.stop, tone: "stop", label: `Stop ${px(p.stop)}` });
  if (p.t1 != null && !p.t1_hit && p.t1 !== p.target) lines.push({ price: p.t1, tone: "target", label: `T1 ${px(p.t1)}${inR(p.t1, p.avg_price, risk0)}` });
  if (p.target != null) lines.push({ price: p.target, tone: "target", main: true, label: `Target ${px(p.target)}${inR(p.target, p.avg_price, risk0)}` });
  return { kind: "position", lines };
}

const NEAR_HIGH = 0.9; // of the 1-year high: backend app/picks/rules.py

export function chartCall(row: ScanRow | undefined, pos: PositionCall | undefined, order: BuyOrder | null): ChartCall | null {
  if (pos) return fromPosition(pos);
  if (order) return { kind: "live", lines: [
    { price: order.price, tone: "buy", label: `Buy near ${px(order.price)}` },
    { price: order.stop, tone: "stop", label: `Stop ${px(order.stop)}` },
    ...(order.target ? [{ price: order.target, tone: "target" as const, main: true, label: `Target ${px(order.target)}` }] : []),
  ] };
  const p = row?.pick;
  if (!p || row.list === "opportunity") return null;
  const lines: ChartCallLine[] = [];
  if (row.list === "radar" && row.price.find((c) => c.key === "high")?.ok === false) lines.push({ price: p.high * NEAR_HIGH, tone: "watch", label: `Near its high ${px(p.high * NEAR_HIGH)}`, sub: "needs a close above" });
  if (p.average !== null && (p.over ?? 0) > ZONE) lines.push({ price: p.average * (1 + ZONE), tone: "watch", label: `Buy zone under ${px(p.average * (1 + ZONE))}` });
  if (lines.length) return { kind: "watch", lines };
  return null;
}
