// Left rail: open positions with their current call, then the scanner lists that drive entry calls.
// Opportunity = broke out, a buy for the next open, Radar = one step away, Universe = everything watched (sorted by checks passed),
// Multibagger = fast-growing companies followed for the long run, sorted by what each needs from him.
import { useMemo, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import DataTable, { columnHelper, type ColMeta } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import type { SortingState } from "@tanstack/react-table";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag, PhaseDot, Readiness } from "./bits";
import MultibaggerList from "./MultibaggerList";
import { onList } from "./multibagger";
import type { List, ScanRow } from "./scanner";

const LISTS: { key: List | "multibagger"; label: string }[] = [
  { key: "universe", label: "Universe" },
  { key: "radar", label: "Radar" },
  { key: "opportunity", label: "Opportunity" },
  { key: "multibagger", label: "Multibagger" },
];

const col = columnHelper<ScanRow>();
const num = (w?: number): ColMeta => ({ numeric: true, width: w });
const columns = [
  col.accessor("symbol", {
    header: "Symbol", meta: { truncate: true },
    // The square is the Daily market phase (blue accumulation, green markup, amber distribution, red markdown);
    // grey before a phase is known.
    cell: (c) => { const r = c.row.original; return (
      <span className="flex min-w-0 items-center gap-1.5">
        {r.phase ? <PhaseDot phase={r.phase} early={r.phaseEarly} />
          : <span aria-hidden className="inline-block size-1.5 shrink-0 rounded-[1px] bg-fg-3" />}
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
    cell: (c) => { const v = c.getValue(), d = v < 10_000 ? 2 : 0; return v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d }); }, // paise don't fit
  }),
  col.accessor("changePct", {
    header: "Chg", meta: num(48),
    cell: (c) => { const v = c.getValue(); return <span className={v >= 0 ? "text-bull" : "text-bear"}>{v >= 0 ? "+" : ""}{v.toFixed(1)}%</span>; },
  }),
];
// A buy passed every check, so its place in the buying order (strongest first) stands there instead.
const buyColumns = [columns[0], col.accessor((r) => r.buy?.rank ?? 0, { id: "rank", header: "Buy", meta: num(36) }), ...columns.slice(2)];
const TABLE: Record<List, { columns: typeof columns; sort: SortingState }> = {
  opportunity: { columns: buyColumns as typeof columns, sort: [{ id: "rank", desc: false }] },
  radar: { columns, sort: [{ id: "score", desc: true }] },
  universe: { columns, sort: [{ id: "score", desc: true }] },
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
  const { scanner, buys, calls, multibagger, scanning, scanError, retryScan, symbol, setSymbol, offline } = useDesk();
  const [posOpen, togglePos] = useOpen("railPositions");
  const [scanOpen, toggleScan] = useOpen("railScanner");
  const [list, setList] = useState<List | "multibagger">("opportunity");
  const counts = useMemo(() => ({
    opportunity: scanner.filter((r) => r.list === "opportunity").length,
    radar: scanner.filter((r) => r.list === "radar").length,
    universe: scanner.length,
  }), [scanner]);
  const growing = multibagger?.rows.filter((r) => onList(r, calls.some((c) => c.symbol === r.symbol))) ?? [];
  const review = growing.some((r) => r.review > 0), ready = growing.some((r) => r.checked && r.price?.ready);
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
            {l.key === "multibagger" ? <span className={cn("num text-[10px]", review ? "text-bear" : ready ? "text-bull" : "text-fg-3")}>{multibagger ? growing.length : "–"}</span>
              : <span className={cn("num text-[10px]", l.key === "opportunity" && counts.opportunity > 0 ? "text-bull" : "text-fg-3")}>{scanning || scanError ? "–" : counts[l.key]}</span>}
          </button>
        ))}
      </div>
      {list === "multibagger" ? <MultibaggerList onPick={onPick} /> : <div className="min-h-0 flex-1 overflow-auto">
        {scanning && !scanner.length ? (
          <div className="flex justify-center px-3 py-10"><SutraLoader label="Loading scan" /></div>
        ) : scanError ? (
          <div role="alert" className="flex flex-col items-center gap-2 px-3 py-8 text-center">
            <p className="text-[12px] text-fg-2">Couldn't load the scan.</p>
            <p className="text-[11px] text-fg-3">{scanError}</p>
            <button type="button" onClick={retryScan}
              className="mt-1 h-7 rounded-sm border border-hairline px-3 text-[12px] text-fg transition-colors hover:bg-elevated">Try again</button>
          </div>
        ) : <DataTable key={list} className="table-fixed" dense scroll={false} data={rows} columns={TABLE[list].columns} rowKey={(r) => r.symbol} selectedKey={symbol}
          initialSort={TABLE[list].sort}
          onRowClick={(r) => { setSymbol(r.symbol); onPick?.(); }}
          empty={offline ? "No symbols" : scanning ? "Scanning…" : list === "opportunity" ? (buys?.market?.rising === false ? "No buys while the Nifty 50 is under its 50-day average." : buys && !buys.market ? "The new rules start with the next evening scan." : "No stock broke out.") : list === "radar" ? "No stock is close to a breakout." : "No symbols watched."} />}
      </div>}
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
