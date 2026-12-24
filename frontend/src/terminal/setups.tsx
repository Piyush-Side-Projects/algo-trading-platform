// Where a stock, a call or a trade came from: the same words in the lists, the Journal and the Report, and right against wrong by setup.
import { cn } from "@/lib/utils";

const NAME: Record<string, string> = { strong: "Strong stock", notice: "Bonus or split", multibagger: "Multibagger", breakout: "Breakout", seven_stage: "Old 7-step" };
export const setupName = (s: string | null | undefined) => (s && NAME[s]) || "Not known";

export interface Outcome { setup?: string | null; right: boolean | null; r?: number } // right null = still open
/** One row for each setup, the most used first. `r`: the results are trades, with their R. */
export function BySetup({ items, what }: { items: Outcome[]; what: "Trades" | "Calls" }) {
  if (!items.length) return null;
  const by = new Map<string, Outcome[]>();
  for (const x of items) by.set(setupName(x.setup), [...(by.get(setupName(x.setup)) ?? []), x]);
  const rows = [...by].sort((a, b) => b[1].length - a[1].length), trades = what === "Trades";
  const head = "px-3 py-1.5 text-right font-normal", cell = "num px-3 py-1.5 text-right";
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[420px] text-[12px]">
        <thead><tr className="border-b border-hairline text-fg-3">
          <th scope="col" className="px-3 py-1.5 text-left font-normal">Setup</th>
          <th scope="col" className={head}>{what}</th><th scope="col" className={head}>Right</th><th scope="col" className={head}>Wrong</th><th scope="col" className={head}>Open</th><th scope="col" className={head}>Right, %</th>
          {trades && <th scope="col" className={head}>Net R</th>}
        </tr></thead>
        <tbody>
          {rows.map(([name, xs]) => {
            const right = xs.filter((x) => x.right === true).length, wrong = xs.filter((x) => x.right === false).length, net = xs.reduce((a, x) => a + (x.r ?? 0), 0);
            return (
              <tr key={name} className="border-b border-hairline last:border-b-0">
                <th scope="row" className={cn("px-3 py-1.5 text-left font-medium", name === "Not known" ? "text-fg-3" : "text-fg")}>{name}</th>
                <td className={cell}>{xs.length}</td><td className={cn(cell, right > 0 && "text-bull")}>{right}</td><td className={cn(cell, wrong > 0 && "text-bear")}>{wrong}</td>
                <td className={cn(cell, "text-fg-2")}>{xs.length - right - wrong}</td>
                <td className={cell}>{right + wrong ? `${Math.round((right / (right + wrong)) * 100)}%` : "–"}</td>
                {trades && <td className={cn(cell, right + wrong ? (net >= 0 ? "text-bull" : "text-bear") : "text-fg-3")}>{right + wrong ? `${net >= 0 ? "+" : "−"}${Math.abs(net).toFixed(2)}` : "–"}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
