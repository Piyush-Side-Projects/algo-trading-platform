// Left rail, Multibagger: the companies followed for the long run, the ones that need something first. What the search found
// and what was dropped stay behind one line. Below them the box to add one, and when the news and the companies were last looked through.
import { useMemo, useState, type FormEvent } from "react";
import DataTable, { columnHelper } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { SutraLoader } from "../brand/SutraMark";
import { useDesk } from "./desk";
import { NEED, ORDER, needOf, onList, type Need } from "./multibagger";
import { dayOf } from "./call";

interface Row { symbol: string; need: Need; on: boolean; ltp: number | null; changePct: number | null }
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

const clock = (iso: string) => {
  const d = new Date(iso), today = d.toDateString() === new Date().toDateString();
  return today ? d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }) : d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
};

export default function MultibaggerList({ onPick }: { onPick?: () => void }) {
  const { multibagger: m, multibaggerFailed, setMultibagger, refreshAccount, calls, live, symbol, setSymbol, offline } = useDesk();
  const [others, setOthers] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const rows = useMemo<Row[]>(() => (m?.rows ?? []).map((g) => {
    const held = calls.some((c) => c.symbol === g.symbol), q = live[g.symbol];
    return { symbol: g.symbol, need: needOf(g, held), on: onList(g, held), ltp: q?.ltp ?? g.price?.close ?? null, changePct: q?.change_pct ?? g.price?.change ?? null };
  }).sort((a, b) => a.symbol.localeCompare(b.symbol)), [m, calls, live]);
  const out = rows.filter((r) => !r.on).length, fresh = rows.filter((r) => r.need === "found").length;

  const add = async (e: FormEvent) => {
    e.preventDefault();
    const s = text.trim().toUpperCase();
    if (!s) return;
    setBusy(true); setError("");
    try { setMultibagger(await api.addMultibagger(s)); setText(""); setSymbol(s); }
    catch (x) { setError(x instanceof Error ? x.message : String(x)); }
    finally { setBusy(false); }
  };

  if (!m) {
    return multibaggerFailed || offline ? (
      <div role="alert" className="flex flex-col items-center gap-2 px-3 py-8 text-center">
        <p className="text-[12px] text-fg-2">Couldn't load the list.</p>
        <button type="button" onClick={refreshAccount} className="mt-1 h-7 rounded-sm border border-hairline px-3 text-[12px] text-fg transition-colors hover:bg-elevated">Try again</button>
      </div>
    ) : <div className="flex justify-center px-3 py-10"><SutraLoader label="Loading list" /></div>;
  }
  const s = m.screen;
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-auto">
        <DataTable className="table-fixed" dense scroll={false} data={others ? rows : rows.filter((r) => r.on)} columns={columns} rowKey={(r) => r.symbol}
          selectedKey={symbol} initialSort={[{ id: "need", desc: false }]} onRowClick={(r) => { setSymbol(r.symbol); onPick?.(); }} empty="No companies followed yet." />
        {out > 0 && (
          <button type="button" onClick={() => setOthers((d) => !d)} aria-expanded={others}
            className="h-8 w-full px-3 text-left text-[12px] text-fg-2 transition-colors hover:bg-elevated hover:text-fg">{others ? "Hide" : "Show"} {out} not followed{fresh > 0 && `, ${fresh} new`}</button>
        )}
      </div>
      <div className="shrink-0 border-t border-hairline p-3">
        <form onSubmit={add} className="flex gap-2">
          <input value={text} onChange={(e) => { setText(e.target.value); setError(""); }} placeholder="NSE symbol" aria-label="Add a company by its NSE symbol" autoCapitalize="characters" autoComplete="off" spellCheck={false}
            className="h-7 min-w-0 flex-1 rounded-sm border border-hairline bg-canvas px-2 text-[12px] text-fg uppercase outline-none placeholder:text-fg-3 placeholder:normal-case focus-visible:border-cta" />
          <button type="submit" disabled={busy || !text.trim()} className="h-7 rounded-sm border border-hairline px-3 text-[12px] text-fg transition-colors hover:bg-elevated disabled:text-fg-3">{busy ? "Adding…" : "Add"}</button>
        </form>
        {error && <p role="alert" className="mt-1.5 text-[11px] leading-snug text-bear">{error}</p>}
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11px]">
          <dt className="text-fg-3">News read</dt>
          <dd className={cn("num text-right", m.news_problem ? "text-warn" : "text-fg-2")}>{m.news_checked ? clock(m.news_checked) : m.news_problem ? "Not working" : "Not yet"}</dd>
          <dt className="text-fg-3">{s.left > 0 ? "Search running" : "Next search"}</dt>
          <dd className={cn("num text-right", s.note?.startsWith("Upstox") ? "text-warn" : "text-fg-2")} title={s.note ?? undefined}>
            {s.left > 0 ? `${s.left.toLocaleString("en-IN")} of ${(s.total ?? 0).toLocaleString("en-IN")} left` : dayOf(s.next)}</dd>
        </dl>
      </div>
    </div>
  );
}
