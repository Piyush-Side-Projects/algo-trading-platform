// Left rail: open positions with their current call, then the scanner lists that drive entry calls.
// Opportunity = in the buy zone, Radar = in range and waiting, Basing = near a low with no setup yet, Universe = everything watched (sorted by 7-stage readiness).
import { useMemo, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import DataTable, { columnHelper, type ColMeta } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag, PhaseDot, Readiness } from "./bits";
import type { List, ScanRow } from "./scanner";

const LISTS: { key: List; label: string }[] = [
  { key: "opportunity", label: "Opportunity" },
  { key: "radar", label: "Radar" },
  { key: "basing", label: "Basing" },
  { key: "universe", label: "Universe" },
];

const col = columnHelper<ScanRow>();
const num = (w?: number): ColMeta => ({ numeric: true, width: w });
const columns = [
  col.accessor("symbol", {
    header: "Symbol", meta: { truncate: true },
    // The square is the Daily market phase (blue accumulation, green markup, amber distribution, red markdown);
    // before a phase is known it falls back to the bias colour.
    cell: (c) => { const r = c.row.original; return (
      <span className="flex min-w-0 items-center gap-1.5">
        {r.phase ? <PhaseDot phase={r.phase} early={r.phaseEarly} />
          : <span className={cn("inline-block size-1.5 shrink-0 rounded-[1px]", r.bias === "bullish" ? "bg-bull" : r.bias === "bearish" ? "bg-bear" : "bg-fg-3")}
            aria-label={`bias ${r.bias}`} />}
        <span className="truncate font-medium text-fg">{c.getValue()}</span>
      </span>
    ); },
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
// Basing stocks have no setup, so no readiness: the list stays in symbol order.
const basingColumns = columns.filter((c) => !("accessorKey" in c && c.accessorKey === "score"));

// Section open/closed, kept in this browser.
function useOpen(key: string): [boolean, () => void] {
  const [open, setOpen] = useState(() => localStorage.getItem(key) !== "0");
  return [open, () => setOpen((o) => { localStorage.setItem(key, o ? "0" : "1"); return !o; })];
}

function SectionHead({ label, open, onToggle, children }: { label: string; open: boolean; onToggle: () => void; children?: ReactNode }) {
  const Icon = open ? ChevronDown : ChevronRight;
  return (
    <button type="button" onClick={onToggle} aria-expanded={open}
      className="flex h-9 w-full shrink-0 items-center gap-1.5 border-b border-hairline px-3 text-left transition-colors hover:bg-elevated">
      <Icon size={14} strokeWidth={1.5} className="text-fg-3" />
      <span className="text-[12px] font-medium text-fg-2">{label}</span>
      <span className="num ml-auto flex items-center gap-1.5 text-[11px] text-fg-3">{children}</span>
    </button>
  );
}

export default function ScannerRail({ onPick }: { onPick?: () => void }) {
  const { scanner, scanning, scanError, retryScan, symbol, setSymbol, offline } = useDesk();
  const [posOpen, togglePos] = useOpen("railPositions");
  const [scanOpen, toggleScan] = useOpen("railScanner");
  const [list, setList] = useState<List>("opportunity");
  const counts = useMemo(() => ({
    opportunity: scanner.filter((r) => r.list === "opportunity").length,
    radar: scanner.filter((r) => r.list === "radar").length,
    basing: scanner.filter((r) => r.list === "basing").length,
    universe: scanner.length,
  }), [scanner]);
  const rows = useMemo(() => (list === "universe" ? scanner : scanner.filter((r) => r.list === list)), [scanner, list]);

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Positions and scanner">
      <Positions onPick={onPick} open={posOpen} onToggle={togglePos} fill={!scanOpen} />
      <SectionHead label="Scanner" open={scanOpen} onToggle={toggleScan}>
        {scanning ? (scanOpen ? null : <SutraLoader size={14} label="Loading scan" />) : counts.universe || null}
      </SectionHead>
      {scanOpen && <>
      <div role="tablist" aria-label="Scanner list" className="flex shrink-0 border-b border-hairline">
        {LISTS.map((l) => (
          <button key={l.key} role="tab" type="button" aria-selected={list === l.key} onClick={() => setList(l.key)}
            className={cn("relative flex h-9 flex-auto flex-col items-center justify-center px-1 text-[12px] text-fg-2 transition-colors hover:text-fg",
              list === l.key && "text-fg after:absolute after:inset-x-1 after:bottom-0 after:h-px after:bg-cta")}>
            <span>{l.label}</span>
            <span className={cn("num text-[10px]", l.key === "opportunity" && counts.opportunity > 0 ? "text-bull" : "text-fg-3")}>{scanning || scanError ? "–" : counts[l.key]}</span>
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {scanning && !scanner.length ? (
          <div className="flex justify-center px-3 py-10"><SutraLoader label="Loading scan" /></div>
        ) : scanError ? (
          <div role="alert" className="flex flex-col items-center gap-2 px-3 py-8 text-center">
            <p className="text-[12px] text-fg-2">Couldn't load the scan.</p>
            <p className="text-[11px] text-fg-3">{scanError}</p>
            <button type="button" onClick={retryScan}
              className="mt-1 h-7 rounded-sm border border-hairline px-3 text-[12px] text-fg transition-colors hover:bg-elevated">Try again</button>
          </div>
        ) : <DataTable key={list === "basing" ? "basing" : "ready"} className="table-fixed" dense scroll={false} data={rows} columns={list === "basing" ? basingColumns : columns} rowKey={(r) => r.symbol} selectedKey={symbol}
          initialSort={list === "basing" ? [{ id: "symbol", desc: false }] : [{ id: "score", desc: true }]}
          onRowClick={(r) => { setSymbol(r.symbol); onPick?.(); }}
          empty={offline ? "No symbols" : scanning ? "Scanning…" : list === "opportunity" ? "Nothing has reached the entry zone." : list === "radar" ? "No buy setup is forming." : list === "basing" ? "No stock is basing near a low." : "No symbols watched."} />}
      </div>
      </>}
    </aside>
  );
}

// Open positions (from Kite) with the call the chart gives for each. Kept short: the scanner below gets the room.
function Positions({ onPick, open, onToggle, fill }: { onPick?: () => void; open: boolean; onToggle: () => void; fill: boolean }) {
  const { calls, symbol, setSymbol } = useDesk();
  return (
    <section className={cn("flex shrink-0 flex-col overflow-hidden", open && (fill ? "min-h-0 flex-1" : "max-h-[40%]"))} aria-label="Open positions">
      <SectionHead label="Open positions" open={open} onToggle={onToggle}>{calls.length}</SectionHead>
      {!open ? null : calls.length ? (<div className="min-h-0 overflow-auto border-b border-hairline">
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
        </ul></div>
      ) : (
        <p className="border-b border-hairline px-3 py-2.5 text-[11px] leading-snug text-fg-3">
          No open positions
        </p>
      )}
    </section>
  );
}
