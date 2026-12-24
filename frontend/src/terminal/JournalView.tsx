// Trade journal: every trade booked from Kite, its result in R, the exit, feelings before / during / after, the
// one-line notes from the check-ins, broken gate rules and fear / greed flags. Tilt status on top.
import { useEffect, useState } from "react";
import DataTable, { columnHelper } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import { api } from "../api";
import type { JournalEntry } from "../types";
import { useDesk } from "./desk";
import { BySetup, setupName } from "./setups";

const jc = columnHelper<JournalEntry>();
const d = (ts: string | null) => (ts ? new Date(ts).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : "–");
const columns = [
  jc.accessor("opened_at", { header: "Opened", meta: { width: 76 }, cell: (c) => d(c.getValue()) }),
  jc.accessor("symbol", {
    header: "Symbol", meta: { width: 168 },
    cell: (c) => (
      <span className="font-medium text-fg">
        {c.getValue()}
        {c.row.original.adopted && <span className="ml-1.5 font-normal text-fg-3" title={`Held before the app. Kite average ${c.row.original.kite_avg_price ?? "–"}; R counted from the day it was taken over.`}>held before</span>}
      </span>
    ),
  }),
  jc.accessor((r) => setupName(r.setup), { id: "setup", header: "Setup", meta: { width: 112 }, cell: (c) => <span className={c.row.original.setup ? "text-fg" : "text-fg-3"}>{c.getValue()}</span> }),
  jc.accessor((r) => r.result_r ?? -999, {
    id: "r", header: "R", meta: { numeric: true, width: 56 },
    cell: (c) => { const r = c.row.original.result_r; return r == null ? <span className="text-fg-3">open</span> : <span className={r >= 0 ? "text-bull" : "text-bear"}>{r >= 0 ? "+" : ""}{r.toFixed(2)}</span>; },
  }),
  jc.accessor((r) => r.exit_reason ?? "", { id: "exit", header: "Exit", meta: { width: 100, wrap: true }, cell: (c) => <span className="text-fg-2">{c.getValue().replace(/_/g, " ") || "–"}</span> }),
  jc.accessor((r) => [r.emotions.before, r.emotions.during, r.emotions.after].map((x) => x ?? "–").join(" / "), { id: "feel", header: "Feelings", meta: { width: 128, wrap: true } }),
  jc.accessor((r) => r.emotions.note, { id: "note", header: "Notes", meta: { wrap: true }, cell: (c) => <span className="text-fg-2">{c.getValue() || "–"}</span> }),
  jc.accessor((r) => [...r.gate_breaches, ...r.flags.map((f) => f.title), ...r.warnings].join("; "), {
    id: "flags", header: "Flags", meta: { wrap: true },
    cell: (c) => <span className={c.getValue() ? "text-warn" : "text-fg-3"}>{c.getValue() || "clean"}</span>,
  }),
];

export default function JournalView() {
  const { tilt, guard, calls } = useDesk();
  const [entries, setEntries] = useState<JournalEntry[]>([]);
  useEffect(() => { api.journal().then((j) => setEntries(j.entries)).catch(() => {}); }, [calls]);
  const t = tilt?.status;
  const closed = entries.filter((e) => e.result_r != null);
  const net = closed.reduce((a, e) => a + (e.result_r ?? 0), 0);
  return (
    <div className="h-full overflow-auto p-4">
      <header className="mb-4">
        <h2 className="text-[14px] font-semibold">Journal</h2>
      </header>
      <dl className="mb-4 flex flex-wrap gap-x-8 gap-y-2 text-[12px]">
        <Item k="Closed trades" v={String(closed.length)} />
        <Item k="Net" v={closed.length ? `${net >= 0 ? "+" : ""}${net.toFixed(2)}R` : "–"} tone={closed.length ? (net >= 0 ? "text-bull" : "text-bear") : undefined} />
        <Item k="Losses in a row" v={String(t?.losses_in_a_row ?? 0)} />
        <Item k="Tilt score" v={`${t?.tilt_score ?? 0} of 7`} tone={(t?.tilt_score ?? 0) >= 2 ? "text-bear" : undefined} />
        <Item k="Risk today" v={`×${t?.risk_factor ?? 1}`} tone={(t?.risk_factor ?? 1) < 1 ? "text-warn" : undefined} />
      </dl>
      {(t?.blocked || guard?.blocked) && <p className="mb-3 max-w-[72ch] rounded-sm bg-bear-tint px-3 py-2 text-[12px] text-bear">{t?.blocked ? t.reason : guard?.reason}</p>}
      {t?.journal_needed && <p className="mb-3 max-w-[72ch] rounded-sm bg-warn-tint px-3 py-2 text-[12px] text-warn">The last losing trade needs a line in its notes before the next buy.</p>}
      {entries.length > 0 && <section className="mb-4 max-w-[640px] rounded-sm border border-hairline bg-panel" aria-label="Results by setup">
        <h3 className="border-b border-hairline px-3 py-2 text-[13px] font-semibold">Results by setup</h3>
        <BySetup what="Trades" items={entries.map((e) => ({ setup: e.setup, right: e.result_r == null ? null : e.result_r > 0, r: e.result_r ?? undefined }))} />
      </section>}
      <section className="rounded-sm border border-hairline bg-panel">
        <DataTable className="min-w-[872px] table-fixed" data={entries} columns={columns} rowKey={(r) => r.plan_id} initialSort={[{ id: "opened_at", desc: true }]}
          empty="No trades yet" />
      </section>
    </div>
  );
}

function Item({ k, v, tone }: { k: string; v: string; tone?: string }) {
  return <div><dt className="text-fg-3">{k}</dt><dd className={cn("num text-[13px] text-fg", tone)}>{v}</dd></div>;
}
