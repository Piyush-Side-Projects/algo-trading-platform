// The Multibagger list (backend app/growth): what each stock needs now, in one tag and one line, the same in the rail, the
// call panel and on the chart.
import type { GrowthRow, PositionCall } from "../types";
import { price } from "./call";

export type Need = "review" | "buy" | "held" | "waiting" | "check" | "found" | "dropped";
export const NEED: Record<Need, { label: string; tone: string }> = {
  review: { label: "Review", tone: "border-bear/40 bg-bear-tint text-bear" },
  buy: { label: "Buy", tone: "border-bull/40 bg-bull-tint text-bull" },
  held: { label: "Held", tone: "border-hairline bg-elevated text-fg" },
  waiting: { label: "Waiting", tone: "border-warn/40 bg-warn-tint text-warn" },
  check: { label: "Check", tone: "border-hairline bg-elevated text-fg-2" },
  found: { label: "New", tone: "border-hairline bg-elevated text-fg-2" },
  dropped: { label: "Dropped", tone: "border-hairline bg-elevated text-fg-3" },
};
export const ORDER: Need[] = ["review", "buy", "held", "waiting", "check", "found", "dropped"];

export function needOf(g: GrowthRow, held: boolean): Need {
  if (g.stage === "dropped" && !held) return "dropped";
  if (g.review > 0) return "review";
  if (held) return "held";
  if (g.stage === "found") return "found";
  return !g.checked ? "check" : g.price?.ready ? "buy" : "waiting";
}
/** Followed: he put it on the list, or he holds it. Everything else the search found stays apart. */
export const onList = (g: GrowthRow, held: boolean) => held || g.stage === "watching";

export function sayOf(g: GrowthRow, need: Need, pos?: PositionCall): string {
  switch (need) {
    case "review": return pos ? "Read the filing below. Sell if it breaks your trust in the accounts or the people." : "Read the filing below before you buy. Buy alerts wait until you mark it as read.";
    case "buy": return `Broke out at ${price(g.price!.close)}. Buy half at the next open. Add the rest after the next good results, if the price is above your buy.`;
    case "held": return pos?.detail ?? "";
    case "waiting": return g.price ? `Approved. Buy when it closes above ${price(g.price.beat)} on high volume.` : "Approved. Its prices load with the next evening scan.";
    case "check": return g.figures && !g.figures.passed ? "Its results miss a check. See which one below before you buy." : "Finish the open checks below. Buy alerts start when all five are ticked.";
    case "found": {
      const traps = g.figures?.checks.filter((c) => c.trap && c.ok === false).length ?? 0;
      return `It passes your screen${traps ? `, but misses ${traps} of the closer checks below` : ""}. It is not followed until you add it to the list.`;
    }
    case "dropped": return g.note || "You dropped it.";
  }
}
