// Left rail: open positions with their current call, then the scanner lists that drive entry calls.
// Opportunity = in the buy zone, Radar = in range and waiting, Universe = everything watched (sorted by 7-stage readiness).
import { useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import DataTable, { columnHelper, type ColMeta } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { useDesk } from "./desk";
import { ActionTag, Readiness } from "./bits";
import type { List, ScanRow } from "./scanner";

const LISTS: { key: List; label: string; hint: string }[] = [
  { key: "opportunity", label: "Opportunity", hint: "Trap and confirmation passed: price is at or coming into the OTE entry zone." },
  { key: "radar", label: "Radar", hint: "Higher-timeframe bias is clear: waiting for levels, the sweep or confirmation." },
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


export default function ScannerRail({ onPick }: { onPick?: () => void }) {
  const { scanner, scanning, symbol, setSymbol } = useDesk();
  const [list, setList] = useState<List>("opportunity");
  const counts = useMemo(() => ({
    opportunity: scanner.filter((r) => r.list === "opportunity").length,
    radar: scanner.filter((r) => r.list === "radar").length,
    universe: scanner.length,
  }), [scanner]);
  const rows = useMemo(() => (list === "universe" ? scanner : scanner.filter((r) => r.list === list)), [scanner, list]);
  const active = LISTS.find((l) => l.key === list)!;

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Positions and scanner">
      <Positions onPick={onPick} />
      <div className="flex h-9 shrink-0 items-center justify-between border-b border-hairline px-3">
        <span className="text-[12px] font-medium text-fg-2">NSE scanner</span>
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
          empty={scanning ? "Scanning…" : list === "opportunity" ? "Nothing has reached the entry zone." : list === "radar" ? "No symbol has a clear bias yet." : "No symbols watched."} />
      </div>
      <p className="shrink-0 border-t border-hairline px-3 py-2 text-[11px] leading-snug text-fg-3">
        Readiness = stages passed in the 7-stage model (1D), each a hard filter. Prices are simulated until the data feed is wired.
      </p>
    </aside>
  );
}

// Open positions (from Kite) with the call the chart gives for each. Kept short: the scanner below gets the room.
function Positions({ onPick }: { onPick?: () => void }) {
  const { calls, kite, symbol, setSymbol } = useDesk();
  const connected = !!kite?.status.connected;
  return (
    <section className="max-h-[40%] shrink-0 overflow-auto border-b border-hairline" aria-label="Open positions">
      <div className="flex h-9 items-center justify-between border-b border-hairline px-3">
        <span className="text-[12px] font-medium text-fg-2">Open positions</span>
        <span className="num text-[11px] text-fg-3">{calls.length}</span>
      </div>
      {calls.length ? (
        <ul>
          {calls.map((c) => (
            <li key={c.symbol}>
              <button type="button" onClick={() => { setSymbol(c.symbol); onPick?.(); }} aria-current={c.symbol === symbol ? "true" : undefined}
                className={cn("flex w-full flex-col gap-0.5 border-b border-hairline px-3 py-2 text-left transition-colors hover:bg-elevated",
                  c.symbol === symbol && "bg-cta-tint")}>
                <span className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-medium text-fg">{c.symbol}</span>
                  <ActionTag a={c.action} />
                </span>
                <span className="text-[11px] leading-snug text-fg-2">{c.headline}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-3 py-2.5 text-[11px] leading-snug text-fg-3">
          {connected ? "No open positions. New trades on Kite show up here with their call." : "Kite not connected, so no positions are read yet."}
        </p>
      )}
    </section>
  );
}
