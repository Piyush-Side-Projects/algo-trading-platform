// The Multibagger list (backend app/growth): what each stock needs now, in one tag and one line, the same in the
// call panel and on the chart.
import type { GrowthRow, PositionCall } from "../types";

export type Need = "review" | "held" | "followed" | "found" | "dropped";
export const NEED: Record<Need, { label: string; tone: string }> = {
  review: { label: "Review", tone: "border-bear/40 bg-bear-tint text-bear" },
  held: { label: "Held", tone: "border-hairline bg-elevated text-fg" },
  followed: { label: "Followed", tone: "border-hairline bg-elevated text-fg-2" },
  found: { label: "New", tone: "border-hairline bg-elevated text-fg-2" },
  dropped: { label: "Dropped", tone: "border-hairline bg-elevated text-fg-3" },
};

export function needOf(g: GrowthRow, held: boolean): Need {
  if (g.stage === "dropped" && !held) return "dropped";
  if (g.review > 0) return "review";
  if (held) return "held";
  if (g.stage === "found") return "found";
  return "followed";
}

export function sayOf(g: GrowthRow, need: Need, pos?: PositionCall): string {
  switch (need) {
    case "review": return pos ? "Read the filing below. Sell if it breaks your trust in the accounts or the people." : "Read the filing below before you buy.";
    case "held": return pos?.detail ?? "";
    case "followed": return "Followed for its filings and results. It becomes a buy only when it passes the numbers of the Universe and every check.";
    case "found": {
      const traps = g.figures?.checks.filter((c) => c.trap && c.ok === false).length ?? 0;
      return `It passes your screen${traps ? `, but misses ${traps} of the closer checks below` : ""}. It is not followed until you add it to the list.`;
    }
    case "dropped": return g.note || "You dropped it.";
  }
}
