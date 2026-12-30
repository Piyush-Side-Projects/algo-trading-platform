// What the Call overlay draws: the prices the right panel shows, as levels, on every chart timeframe. The same three for every stock:
// buy (or bought), stop-loss and target. Solid for an open trade and for a stock on Opportunity, dashed for one that isn't a buy yet.
import type { ChartCall, ChartCallLine } from "../components/PriceChart";
import type { PositionCall } from "../types";
import { price as px } from "./call";
import { heldTarget, type Plan, type Reading, type Target } from "./plan";

const inR = (p: number, ref: number | null, stop: number | null) => (ref != null && stop != null && ref > stop ? `, ${((p - ref) / (ref - stop)).toFixed(1)}R` : "");
const goal = (t: Target, ref: number, stop: number | null): ChartCallLine =>
  ({ price: t.price, tone: "target", main: true, label: `${t.from === "its plan" || t.from === "sell order" ? "Target" : "Guide target"} ${px(t.price)}${inR(t.price, ref, stop)}` });

export function heldCall(p: PositionCall, reading: Reading | null): ChartCall {
  const lines: ChartCallLine[] = [{ price: p.avg_price, tone: "buy", label: `${p.adopted ? "Taken over" : "Bought"} ${px(p.avg_price)}` }];
  const risk0 = p.initial_stop ?? p.stop, target = heldTarget(reading, p);
  if (p.stop != null) lines.push({ price: p.stop, tone: "stop", label: `Stop ${px(p.stop)}` });
  if (p.t1 != null && !p.t1_hit && p.t1 !== p.target) lines.push({ price: p.t1, tone: "target", label: `T1 ${px(p.t1)}${inR(p.t1, p.avg_price, risk0)}` });
  if (target) lines.push(goal(target, p.avg_price, risk0));
  return { kind: "position", lines };
}

export function planCall(p: Plan, listed: boolean): ChartCall {
  const word = { limit: "at", close: "near the close, now", open: "near", above: "above" }[p.way];
  return { kind: listed ? "live" : "watch", lines: [
    { price: p.buy, tone: "buy", label: `Buy ${word} ${px(p.buy)}` },
    { price: p.stop, tone: "stop", label: `Stop ${px(p.stop)}` },
    ...(p.target ? [goal(p.target, p.buy, p.stop)] : []),
  ] };
}
