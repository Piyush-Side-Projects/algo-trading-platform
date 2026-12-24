// Left rail, Multibagger: the companies followed for the long run, the ones that need something first. What the weekly search
// finds is not here: its alert opens the stock, and the call panel adds it.
import { useMemo } from "react";
import DataTable, { columnHelper } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { SutraLoader } from "../brand/SutraMark";
import { useDesk } from "./desk";
import { NEED, ORDER, needOf, onList, type Need } from "./multibagger";

interface Row { symbol: string; need: Need; ltp: number | null; changePct: number | null }
const col = columnHelper<Row>();
const columns = [
  col.accessor("symbol", { header: "Symbol", meta: { truncate: true }, cell: (c) => <span className="block truncate font-medium text-fg" title={c.getValue()}>{c.getValue()}</span> }),
  col.accessor((r) => ORDER.indexOf(r.need), {
    id: "need", header: "Now", meta: { width: 60 },
    cell: (c) => { const n = NEED[c.row.original.need]; return <span className={cn("inline-flex h-5 items-center rounded-sm border px-1 text-[11px] font-medium", n.tone)}>{n.label}</span>; },
  }),
  col.accessor((r) => r.ltp ?? -1, {
    id: "ltp", header: "LTP", meta: { numeric: true, width: 58 },
    cell: (c) => { const v = c.row.original.ltp; if (v == null) return <span className="text-fg-3">–</span>; const d = v < 1000 ? 2 : 0; return v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }); },
  }),
  col.accessor((r) => r.changePct ?? 0, {
    id: "chg", header: "Chg", meta: { numeric: true, width: 46 },
    cell: (c) => { const v = c.row.original.changePct; return v == null ? <span className="text-fg-3">–</span> : <span className={v >= 0 ? "text-bull" : "text-bear"}>{v >= 0 ? "+" : ""}{v.toFixed(1)}%</span>; },
  }),
];

export default function MultibaggerList({ onPick }: { onPick?: () => void }) {
  const { multibagger: m, multibaggerFailed, refreshAccount, calls, live, symbol, setSymbol, offline } = useDesk();
  const rows = useMemo<Row[]>(() => (m?.rows ?? []).flatMap((g) => {
    const held = calls.some((c) => c.symbol === g.symbol), q = live[g.symbol];
    return onList(g, held) ? [{ symbol: g.symbol, need: needOf(g, held), ltp: q?.ltp ?? g.price?.close ?? null, changePct: q?.change_pct ?? g.price?.change ?? null }] : [];
  }).sort((a, b) => a.symbol.localeCompare(b.symbol)), [m, calls, live]);
  if (!m) {
    return multibaggerFailed || offline ? (
      <div role="alert" className="flex flex-col items-center gap-2 px-3 py-8 text-center">
        <p className="text-[12px] text-fg-2">Couldn't load the list.</p>
        <button type="button" onClick={refreshAccount} className="mt-1 h-7 rounded-sm border border-hairline px-3 text-[12px] text-fg transition-colors hover:bg-elevated">Try again</button>
      </div>
    ) : <div className="flex justify-center px-3 py-10"><SutraLoader label="Loading list" /></div>;
  }
  return (
    <div className="min-h-0 flex-1 overflow-auto">
      <DataTable className="table-fixed" dense scroll={false} data={rows} columns={columns} rowKey={(r) => r.symbol}
        selectedKey={symbol} initialSort={[{ id: "need", desc: false }]} onRowClick={(r) => { setSymbol(r.symbol); onPick?.(); }} empty="No companies followed yet." />
    </div>
  );
}
