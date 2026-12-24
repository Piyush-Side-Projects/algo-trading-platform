// Left rail: open positions with their current call, then the lists of the live setup, best first (scanner.ts). Opportunity = a buy
// for the next open, Radar = waits for its price or an open check, Universe = every stock whose numbers pass.
import { useMemo, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import DataTable, { columnHelper, type ColMeta } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag } from "./bits";
import type { List, ScanRow } from "./scanner";

type Tab = Exclude<List, "own">;
const TABS: { key: Tab; label: string }[] = [{ key: "universe", label: "Universe" }, { key: "radar", label: "Radar" }, { key: "opportunity", label: "Opportunity" }];

const col = columnHelper<ScanRow>();
const num = (w?: number): ColMeta => ({ numeric: true, width: w });
const signed = (v: number, digits: number) => <span className={v >= 0 ? "text-bull" : "text-bear"}>{v >= 0 ? "+" : "−"}{Math.abs(v).toFixed(digits)}%</span>;
const symbol = col.accessor("symbol", {
  header: "Stock", meta: { truncate: true },
  cell: (c) => { const r = c.row.original; return (
    <span className="block py-1 leading-tight">
      <span className="block truncate font-medium text-fg">{c.getValue()}</span>
      <span className="block truncate text-[11px] text-fg-3">{r.notice ? `Short trade on ${r.notice}` : r.list === "own" ? "Your Multibagger list" : r.theme || r.name}</span>
    </span>
  ); },
});
const six = col.accessor((r) => (r.pick?.six ?? 0) * 100, { id: "six", header: "6 mo", meta: num(50), sortDescFirst: true, cell: (c) => (c.row.original.pick?.six == null ? <span className="text-fg-3">–</span> : signed(c.getValue(), 0)) });
const ltp = col.accessor("ltp", {
  header: "LTP", meta: num(68),
  cell: (c) => { const v = c.getValue(), d = v < 10_000 ? 2 : 0; return (
    <span className="block py-1 leading-tight">
      <span className="block">{v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })}</span>
      <span className="block text-[11px]" title="Change today">{signed(c.row.original.changePct, 1)}</span>
    </span>
  ); }, // paise don't fit over 10,000
});
// Radar: how many company checks are still open. Amber when they are all that is missing.
const open = col.accessor("open", { header: "Open", meta: num(44), sortDescFirst: true,
  cell: (c) => { const r = c.row.original; return r.list === "own" || !c.getValue() ? <span className="text-fg-3">–</span> : <span className={r.ready ? "font-medium text-warn" : "text-fg-2"} title={`${c.getValue()} company checks not answered yet${r.ready ? ", and the price is ready" : ""}`}>{c.getValue()}</span>; } });
const COLUMNS = { opportunity: [symbol, six, ltp], radar: [symbol, six, ltp, open], universe: [symbol, six, ltp] } as Record<Tab, (typeof symbol)[]>;

const EMPTY: Record<Tab, string> = {
  opportunity: "No buy tonight. A stock gets here when every check has passed and its price is right.",
  radar: "No company has passed its checks yet.",
  universe: "The first list comes with the next evening scan.",
};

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
  const { scanner, calls, scanning, scanError, retryScan, symbol, setSymbol, offline } = useDesk();
  const [posOpen, togglePos] = useOpen("railPositions");
  const [scanOpen, toggleScan] = useOpen("railScanner");
  const [list, setList] = useState<Tab>("opportunity");
  const rows = useMemo<Record<Tab, ScanRow[]>>(() => ({
    opportunity: scanner.filter((r) => r.list === "opportunity"),
    radar: scanner.filter((r) => r.list === "radar" || (r.list === "own" && !calls.some((c) => c.symbol === r.symbol))), // held ones are under Open positions
    universe: scanner.filter((r) => r.list !== "own" && r.pick),
  }), [scanner, calls]);

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Positions and scanner">
      <Positions onPick={onPick} open={posOpen} onToggle={togglePos} fill={!scanOpen} />
      <SectionHead label="Scanner" open={scanOpen} onToggle={toggleScan}>
        {scanning ? (scanOpen ? null : <SutraLoader size={14} label="Loading scan" />) : rows.universe.length || null}
      </SectionHead>
      {scanOpen && <>
      <div role="tablist" aria-label="Scanner list" className="flex shrink-0 border-b border-hairline">
        {TABS.map((l) => (
          <button key={l.key} role="tab" type="button" aria-selected={list === l.key} onClick={() => setList(l.key)}
            className={cn("relative flex h-9 flex-auto flex-col items-center justify-center px-1 text-[12px] text-fg-2 transition-colors hover:text-fg",
              list === l.key && "text-fg after:absolute after:inset-x-1 after:bottom-0 after:h-px after:bg-cta")}>
            <span>{l.label}</span>
            <span className={cn("num text-[10px]", l.key === "opportunity" && rows.opportunity.length > 0 ? "text-bull" : "text-fg-3")}>{scanning || scanError ? "–" : rows[l.key].length}</span>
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
        ) : <DataTable key={list} className="table-fixed" dense scroll={false} data={rows[list]} columns={COLUMNS[list]} rowKey={(r) => r.symbol} selectedKey={symbol}
          onRowClick={(r) => { setSymbol(r.symbol); onPick?.(); }}
          empty={offline ? "No stocks" : EMPTY[list]} />}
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
