// Left rail: the scanner lists that will drive calls. Opportunity = in the buy zone, Radar = in range and waiting,
// Universe = everything watched. Each list is sorted by 7-stage readiness.
import { useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import DataTable, { columnHelper, type ColMeta } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { useDesk } from "./desk";
import type { List, ScanRow } from "./scanner";

const LISTS: { key: List; label: string; hint: string }[] = [
  { key: "opportunity", label: "Opportunity", hint: "Bias set, price in discount and at an OB / FVG / zone or in the OTE band." },
  { key: "radar", label: "Radar", hint: "Bias set and a live impulse range: waiting for price to reach the zone." },
  { key: "universe", label: "Universe", hint: "Every watched NSE symbol." },
];

const col = columnHelper<ScanRow>();
const num = (w?: number): ColMeta => ({ numeric: true, width: w });
const columns = [
  col.accessor("symbol", {
    header: "Symbol", meta: { truncate: true },
    cell: (c) => (
      <span className="flex min-w-0 items-center gap-1.5">
        <span className={cn("inline-block size-1.5 shrink-0 rounded-[1px]", c.row.original.bias === "bullish" ? "bg-bull" : c.row.original.bias === "bearish" ? "bg-bear" : "bg-fg-3")}
          aria-label={`bias ${c.row.original.bias}`} />
        <span className="truncate font-medium text-fg">{c.getValue()}</span>
      </span>
    ),
  }),
  col.accessor("score", {
    header: "Ready", meta: num(52), sortDescFirst: true,
    cell: (c) => <Readiness score={c.getValue()} />,
  }),
  col.accessor("ltp", {
    header: "LTP", meta: num(66),
    cell: (c) => c.getValue().toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  }),
  col.accessor("changePct", {
    header: "Chg", meta: num(48),
    cell: (c) => { const v = c.getValue(); return <span className={v >= 0 ? "text-bull" : "text-bear"}>{v >= 0 ? "+" : ""}{v.toFixed(1)}%</span>; },
  }),
];

export function Readiness({ score }: { score: number }) {
  return (
    <span className="inline-flex items-center gap-1" aria-label={`${score} of 7 stages`}>
      <span className="flex gap-[2px]" aria-hidden>
        {Array.from({ length: 7 }, (_, i) => (
          <span key={i} className={cn("h-2.5 w-[3px] rounded-[1px]", i < score ? (score >= 6 ? "bg-bull" : score >= 4 ? "bg-warn" : "bg-fg-2") : "bg-elevated")} />
        ))}
      </span>
      <span className="text-fg-2">{score}</span>
    </span>
  );
}

export default function ScannerRail({ onPick }: { onPick?: () => void }) {
  const { scanner, scanning, symbol, setSymbol } = useDesk();
  const [list, setList] = useState<List>("opportunity");
  const counts = useMemo(() => ({
    opportunity: scanner.filter((r) => r.list === "opportunity").length,
    radar: scanner.filter((r) => r.list === "radar").length,
    universe: scanner.length,
  }), [scanner]);
  const rows = useMemo(() => (list === "universe" ? scanner : scanner.filter((r) => r.list === list)), [scanner, list]);
  const provisional = scanner.some((r) => r.source === "provisional");
  const active = LISTS.find((l) => l.key === list)!;

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Scanner">
      <div className="flex h-9 shrink-0 items-center justify-between border-b border-hairline px-3">
        <span className="label">NSE scanner</span>
        <span className="num flex items-center gap-1.5 text-[11px] text-fg-3">
          {scanning && <Loader2 size={12} strokeWidth={1.5} className="animate-spin" />}1D
        </span>
      </div>
      <div role="tablist" aria-label="Scanner list" className="grid shrink-0 grid-cols-3 border-b border-hairline">
        {LISTS.map((l) => (
          <button key={l.key} role="tab" type="button" aria-selected={list === l.key} onClick={() => setList(l.key)}
            className={cn("relative flex h-9 flex-col items-center justify-center text-[12px] text-fg-2 transition-colors hover:text-fg",
              list === l.key && "text-fg after:absolute after:inset-x-2 after:bottom-0 after:h-px after:bg-cta")}>
            <span>{l.label}</span>
            <span className={cn("num text-[10px]", l.key === "opportunity" && counts.opportunity > 0 ? "text-bull" : "text-fg-3")}>{counts[l.key]}</span>
          </button>
        ))}
      </div>
      <p className="shrink-0 border-b border-hairline px-3 py-2 text-[11px] leading-snug text-fg-3">{active.hint}</p>
      <div className="min-h-0 flex-1 overflow-auto">
        <DataTable className="table-fixed" dense data={rows} columns={columns} rowKey={(r) => r.symbol} selectedKey={symbol}
          initialSort={[{ id: "score", desc: true }]}
          onRowClick={(r) => { setSymbol(r.symbol); onPick?.(); }}
          empty={scanning ? "Scanning…" : list === "opportunity" ? "Nothing in a buy zone right now." : "No symbols in this list."} />
      </div>
      <p className="shrink-0 border-t border-hairline px-3 py-2 text-[11px] leading-snug text-fg-3">
        {provisional
          ? "Readiness is provisional: 7 checks from the current engines until the 7-stage model is merged. Prices are simulated."
          : "Readiness = stages passed in the 7-stage model."}
      </p>
    </aside>
  );
}
