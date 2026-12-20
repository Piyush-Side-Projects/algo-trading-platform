// Left rail: open positions with their current call, then the scanner lists that drive entry calls.
// Opportunity = in the buy zone, Radar = in range and waiting, Universe = everything watched (sorted by 7-stage readiness).
import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Loader2 } from "lucide-react";
import DataTable, { columnHelper, type ColMeta } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { useDesk } from "./desk";
import { ActionTag, Readiness } from "./bits";
import type { List, ScanRow } from "./scanner";

const LISTS: { key: List; label: string }[] = [
  { key: "opportunity", label: "Opportunity" },
  { key: "radar", label: "Radar" },
  { key: "universe", label: "Universe" },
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
  const { scanner, scanning, symbol, setSymbol, offline } = useDesk();
  const [list, setList] = useState<List>("opportunity");
  const counts = useMemo(() => ({
    opportunity: scanner.filter((r) => r.list === "opportunity").length,
    radar: scanner.filter((r) => r.list === "radar").length,
    universe: scanner.length,
  }), [scanner]);
  const rows = useMemo(() => (list === "universe" ? scanner : scanner.filter((r) => r.list === list)), [scanner, list]);
  const [posOpen, setPosOpen] = useRemembered("railPositions");
  const [scanOpen, setScanOpen] = useRemembered("railScanner");

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Positions and scanner">
      <Positions onPick={onPick} open={posOpen} onToggle={() => setPosOpen(!posOpen)} grow={!scanOpen} />
      <SectionHead label="Scanner" open={scanOpen} onToggle={() => setScanOpen(!scanOpen)} controls="rail-scanner">
        {scanning && <Loader2 size={12} strokeWidth={1.5} className="animate-spin" />}
        {!scanOpen && counts.opportunity > 0 && <span className="text-bull">{counts.opportunity} ready</span>}
      </SectionHead>
      {scanOpen && <div id="rail-scanner" className="flex min-h-0 flex-1 flex-col">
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
      <div className="min-h-0 flex-1 overflow-auto">
        <DataTable className="table-fixed" dense data={rows} columns={columns} rowKey={(r) => r.symbol} selectedKey={symbol}
          initialSort={[{ id: "score", desc: true }]}
          onRowClick={(r) => { setSymbol(r.symbol); onPick?.(); }}
          empty={offline ? "No symbols" : scanning ? "Scanning…" : list === "opportunity" ? "Nothing has reached the entry zone." : list === "radar" ? "No symbol has a clear bias yet." : "No symbols watched."} />
      </div>
      </div>}
    </aside>
  );
}

// Open positions (from Kite) with the call the chart gives for each. Kept short: the scanner below gets the room.
// When the scanner is collapsed the positions take the whole rail.
function Positions({ onPick, open, onToggle, grow }: { onPick?: () => void; open: boolean; onToggle: () => void; grow: boolean }) {
  const { calls, symbol, setSymbol } = useDesk();
  return (
    <section className={cn("flex shrink-0 flex-col", open && (grow ? "min-h-0 flex-1" : "max-h-[40%]"))} aria-label="Open positions">
      <SectionHead label="Open positions" open={open} onToggle={onToggle} controls="rail-positions">{calls.length}</SectionHead>
      {!open ? null : calls.length ? (
        <ul id="rail-positions" className="min-h-0 overflow-auto">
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
        <p id="rail-positions" className="border-b border-hairline px-3 py-2.5 text-[11px] leading-snug text-fg-3">
          No open positions
        </p>
      )}
    </section>
  );
}

// Rail section header: the whole row opens and closes the section; the choice is kept in this browser.
function SectionHead({ label, open, onToggle, controls, children }: { label: string; open: boolean; onToggle: () => void; controls: string; children?: React.ReactNode }) {
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={controls}
      className="flex h-9 w-full shrink-0 items-center gap-1.5 border-b border-hairline px-3 text-left text-fg-2 transition-colors hover:bg-elevated hover:text-fg">
      <Icon size={14} strokeWidth={1.5} className="shrink-0 text-fg-3" />
      <span className="text-[12px] font-medium">{label}</span>
      <span className="num ml-auto flex items-center gap-1.5 text-[11px] text-fg-3">{children}</span>
    </button>
  );
}

function useRemembered(key: string): [boolean, (v: boolean) => void] {
  const [open, setOpen] = useState(() => localStorage.getItem(key) !== "0");
  return [open, (v: boolean) => { setOpen(v); localStorage.setItem(key, v ? "1" : "0"); }];
}
