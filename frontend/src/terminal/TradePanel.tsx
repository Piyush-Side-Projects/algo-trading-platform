// Right panel: [7-Stage] | [Risk Gate & Plan] | [Tilt & Journal], with the gate verdict bar always at the foot.
import { useMemo } from "react";
import { Check, CircleDashed, FileText, OctagonX, ShieldCheck, X } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import DataTable, { columnHelper } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import type { JournalEntry } from "../types";
import { api } from "../api";
import { useEffect, useState } from "react";
import { useDesk } from "./desk";
import { Readiness } from "./ScannerRail";
import type { Check as StageCheck, ScanRow } from "./scanner";

const ICON = { size: 14, strokeWidth: 1.5 } as const;
const fmt = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export type View = "chart" | "lab" | "mtf" | "backtest" | "risk" | "manage" | "psych" | "orders";

export interface GateRule { key: string; title: string; ok: boolean | null; detail: string }
interface Sizing { entry: number; stop: number; target: number | null; perShare: number; shares: number; riskPct: number; positionPct: number; rr: number | null }

// Client-side mirror of the backend RiskGate rules, so the block reason is visible before an order is tried.
// The backend gate stays the authority: every order still goes through it.
function useGate(row: ScanRow | undefined) {
  const { gate, tilt, psych, plans, funds, symbol } = useDesk();
  return useMemo(() => {
    const riskCap = gate?.params.risk_pct ?? 1;
    const posCap = gate?.params.max_position_pct ?? 50;
    const equity = funds?.equity ?? 0;
    let sizing: Sizing | null = null;
    if (row?.entry != null && row.stop != null && equity > 0 && row.entry !== row.stop) {
      const perShare = Math.abs(row.entry - row.stop);
      const shares = Math.floor((equity * riskCap) / 100 / perShare);
      sizing = {
        entry: row.entry, stop: row.stop, target: row.target, perShare, shares,
        riskPct: (shares * perShare * 100) / equity, positionPct: (shares * row.entry * 100) / equity,
        rr: row.target != null ? Math.abs(row.target - row.entry) / perShare : null,
      };
    }
    const plan = plans.find((p) => p.symbol === symbol && p.status === "planned");
    const st = gate?.status;
    const rules: GateRule[] = [
      { key: "setup", title: "Setup with entry and stop", ok: sizing !== null, detail: sizing ? `Entry ${fmt(sizing.entry)}, stop ${fmt(sizing.stop)}.` : "No live setup with an entry and a stop on 1D." },
      { key: "plan", title: "Written trade plan", ok: !!plan, detail: plan ? `${plan.id}: entry ${fmt(plan.entry)}, stop ${fmt(plan.stop)}.` : `No planned trade for ${symbol}. Write one in Trade management.` },
      { key: "risk", title: `Risk ≤ ${riskCap}% of equity`, ok: sizing ? sizing.riskPct <= riskCap + 1e-9 : null, detail: sizing ? `${sizing.riskPct.toFixed(2)}% at ${sizing.shares} shares.` : "Needs a setup." },
      { key: "cap", title: `Position ≤ ${posCap}% cap`, ok: sizing ? sizing.positionPct <= posCap : null, detail: sizing ? `${sizing.positionPct.toFixed(1)}% of equity in one position.` : "Needs a setup." },
      { key: "day", title: "Daily loss limit", ok: st ? st.day_r > -st.daily_limit_r : null, detail: st ? `${st.day_r.toFixed(2)}R of −${st.daily_limit_r}R.` : "…" },
      { key: "week", title: "Weekly loss limit", ok: st ? st.week_r > -st.weekly_limit_r : null, detail: st ? `${st.week_r.toFixed(2)}R of −${st.weekly_limit_r}R.` : "…" },
      { key: "tilt", title: "No tilt cooldown", ok: tilt ? !tilt.status.blocked : null, detail: tilt?.status.blocked ? tilt.status.reason : `Tilt score ${tilt?.status.tilt_score ?? 0}.` },
      { key: "guard", title: "Psychology guard", ok: psych ? !psych.guard.blocked : null, detail: psych?.guard.blocked ? psych.guard.reason : `${psych?.guard.new_trades_today ?? 0} new trades today.` },
    ];
    if (st?.blocked && st.reason) rules.push({ key: "limits", title: "Loss limits", ok: false, detail: st.reason });
    const failed = rules.filter((r) => r.ok === false);
    return { rules, failed, sizing, plan, equity };
  }, [gate, tilt, psych, plans, funds, symbol, row]);
}

export default function TradePanel({ onOpen }: { onOpen: (v: View) => void }) {
  const { scanner, symbol } = useDesk();
  const row = scanner.find((r) => r.symbol === symbol);
  const g = useGate(row);
  const blocked = g.failed.length > 0;

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Trade panel">
      <Tabs defaultValue="stages" className="min-h-0 flex-1 gap-0">
        <TabsList variant="line" className="h-9 w-full shrink-0 justify-start rounded-none border-b border-hairline px-1">
          <TabsTrigger value="stages" className="flex-none px-2.5 text-[12px]">7-Stage</TabsTrigger>
          <TabsTrigger value="gate" className="flex-none px-2.5 text-[12px]">Risk gate & plan</TabsTrigger>
          <TabsTrigger value="tilt" className="flex-none px-2.5 text-[12px]">Tilt & journal</TabsTrigger>
        </TabsList>
        <TabsContent value="stages" className="min-h-0 overflow-auto"><Stages row={row} /></TabsContent>
        <TabsContent value="gate" className="min-h-0 overflow-auto"><GateTab g={g} onOpen={onOpen} /></TabsContent>
        <TabsContent value="tilt" className="min-h-0 overflow-auto"><TiltJournal onOpen={onOpen} /></TabsContent>
      </Tabs>

      {/* Signature element: the gate verdict. Green only when every rule passes. */}
      <div className={cn("shrink-0 border-t px-3 py-2.5", blocked ? "border-bear/40 bg-bear-tint" : "border-bull/40 bg-bull-tint")} role="status" aria-live="polite">
        <div className={cn("flex items-center gap-2 text-[13px] font-medium", blocked ? "text-bear" : "text-bull")}>
          {blocked ? <OctagonX {...ICON} /> : <ShieldCheck {...ICON} />}
          {blocked ? `Blocked: ${g.failed[0].title.toLowerCase()}` : "Gate clear"}
        </div>
        {blocked && <p className="mt-0.5 text-[11px] leading-snug text-fg-2">{g.failed[0].detail}{g.failed.length > 1 ? ` (+${g.failed.length - 1} more)` : ""}</p>}
        <Button size="sm" disabled={blocked} onClick={() => onOpen("orders")}
          className="mt-2 h-7 w-full rounded-sm text-[12px] disabled:bg-elevated disabled:text-fg-3 disabled:opacity-100">
          {blocked ? "Execution disabled" : "Open order ticket"}
        </Button>
      </div>
    </aside>
  );
}

function StatusIcon({ s }: { s: StageCheck["status"] | "ok" | "fail" | "na" }) {
  if (s === "pass" || s === "ok") return <Check {...ICON} className="mt-px shrink-0 text-bull" aria-label="pass" />;
  if (s === "fail") return <X {...ICON} className="mt-px shrink-0 text-bear" aria-label="fail" />;
  return <CircleDashed {...ICON} className="mt-px shrink-0 text-fg-3" aria-label="not checked" />;
}

function Stages({ row }: { row: ScanRow | undefined }) {
  if (!row) return <p className="p-3 text-[12px] text-fg-3">Scanning this symbol…</p>;
  return (
    <div className="p-3">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <div className="text-[13px] font-semibold">{row.symbol} <span className="font-normal text-fg-2">1D</span></div>
          <div className="text-[11px] text-fg-3">{row.source === "seven_stage" ? "7-stage model" : "Provisional 7 checks"} · bias <span className={row.bias === "bullish" ? "text-bull" : row.bias === "bearish" ? "text-bear" : ""}>{row.bias}</span></div>
        </div>
        <Readiness score={row.score} />
      </div>
      <ol className="flex flex-col">
        {row.checks.map((c, i) => (
          <li key={c.key} className="flex gap-2 border-t border-hairline py-2">
            <span className="num w-4 shrink-0 text-[11px] text-fg-3">{i + 1}</span>
            <StatusIcon s={c.status} />
            <div className="min-w-0">
              <div className={cn("text-[12px]", c.status === "pass" ? "text-fg" : "text-fg-2")}>{c.title}</div>
              <div className="text-[11px] leading-snug text-fg-3">{c.detail}</div>
            </div>
          </li>
        ))}
      </ol>
      {row.blocker && <p className="mt-2 rounded-sm bg-warn-tint px-2 py-1.5 text-[11px] text-warn">Next: {row.blocker}</p>}
      <p className="mt-3 text-[11px] text-fg-3">Analysis only, no orders.</p>
    </div>
  );
}

function GateTab({ g, onOpen }: { g: ReturnType<typeof useGate>; onOpen: (v: View) => void }) {
  const s = g.sizing;
  return (
    <div className="p-3">
      <div className="label mb-2">Trade plan</div>
      {s ? (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12px]">
          <Row k="Entry" v={fmt(s.entry)} />
          <Row k="Stop" v={fmt(s.stop)} tone="text-bear" />
          <Row k="Target" v={s.target != null ? fmt(s.target) : "–"} tone="text-bull" />
          <Row k="R:R" v={s.rr != null ? `1:${s.rr.toFixed(1)}` : "–"} />
          <Row k="Risk / share" v={fmt(s.perShare)} />
          <Row k="Shares" v={String(s.shares)} />
          <Row k="Risk" v={`${s.riskPct.toFixed(2)}%`} />
          <Row k="Position" v={`${s.positionPct.toFixed(1)}%`} />
        </dl>
      ) : <p className="text-[12px] text-fg-3">No live setup on 1D for this symbol.</p>}
      <p className="mt-1.5 text-[11px] text-fg-3">Sized at the gate's risk % of equity {g.equity ? `₹${g.equity.toLocaleString("en-IN")}` : ""}. Levels from the current OTE / 7-stage setup.</p>

      <div className="label mt-4 mb-1">Gate rules</div>
      <ul>
        {g.rules.map((r) => (
          <li key={r.key} className="flex gap-2 border-t border-hairline py-1.5">
            <StatusIcon s={r.ok === null ? "na" : r.ok ? "ok" : "fail"} />
            <div className="min-w-0">
              <div className={cn("text-[12px]", r.ok === false ? "text-bear" : "text-fg")}>{r.title}</div>
              <div className="text-[11px] leading-snug text-fg-3">{r.detail}</div>
            </div>
          </li>
        ))}
      </ul>
      <Button variant="outline" size="sm" className="mt-3 h-7 w-full rounded-sm border-hairline bg-transparent text-[12px]" onClick={() => onOpen("manage")}>
        <FileText {...ICON} />{g.plan ? "Review plan in Trade management" : "Write a trade plan"}
      </Button>
    </div>
  );
}

function Row({ k, v, tone }: { k: string; v: string; tone?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <dt className="text-fg-3">{k}</dt><dd className={cn("num text-fg", tone)}>{v}</dd>
    </div>
  );
}

const jcol = columnHelper<JournalEntry>();
const journalColumns = [
  jcol.accessor("symbol", { header: "Symbol", cell: (c) => <span className="text-fg">{c.getValue()}</span> }),
  jcol.accessor((r) => r.result_r ?? 0, {
    id: "r", header: "R", meta: { numeric: true },
    cell: (c) => { const r = c.row.original.result_r; return r == null ? <span className="text-fg-3">open</span> : <span className={r >= 0 ? "text-bull" : "text-bear"}>{r >= 0 ? "+" : ""}{r.toFixed(2)}</span>; },
  }),
  jcol.accessor((r) => r.tag ?? r.suggested_tag, { id: "tag", header: "Tag", cell: (c) => <span className="text-fg-2">{c.getValue() || "–"}</span> }),
];

function TiltJournal({ onOpen }: { onOpen: (v: View) => void }) {
  const { tilt } = useDesk();
  const [entries, setEntries] = useState<JournalEntry[]>([]);
  useEffect(() => { api.journal().then((j) => setEntries(j.entries)).catch(() => {}); }, []);
  const t = tilt?.status;
  return (
    <div className="flex flex-col">
      <div className="p-3">
        <div className="label mb-2">Tilt check</div>
        {t ? (
          <>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12px]">
              <Row k="Tilt score" v={String(t.tilt_score)} tone={t.tilt_score >= 2 ? "text-bear" : undefined} />
              <Row k="Losses in a row" v={String(t.losses_in_a_row)} />
              <Row k="Risk factor" v={`×${t.risk_factor}`} tone={t.risk_factor < 1 ? "text-warn" : undefined} />
              <Row k="Cooldown" v={t.cooldown_until ? new Date(t.cooldown_until).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }) : "none"} />
            </dl>
            {t.tilt_signs_today.length > 0 && (
              <ul className="mt-2 flex flex-col gap-1">
                {t.tilt_signs_today.map((s) => <li key={s} className="rounded-sm bg-warn-tint px-2 py-1 text-[11px] text-warn">{tilt?.signs[s] ?? s}</li>)}
              </ul>
            )}
            {t.journal_needed && <p className="mt-2 text-[11px] text-warn">Journal needed: {t.journal_needed}</p>}
            {t.blocked && <p className="mt-2 text-[11px] text-bear">{t.reason}</p>}
          </>
        ) : <p className="text-[12px] text-fg-3">Loading…</p>}
      </div>
      <div className="label border-t border-hairline px-3 pt-3 pb-1">Journal (R-multiples)</div>
      <DataTable data={entries} columns={journalColumns} rowKey={(r) => r.plan_id} initialSort={[]} empty="No trades logged yet." />
      <div className="p-3">
        <Button variant="outline" size="sm" className="h-7 w-full rounded-sm border-hairline bg-transparent text-[12px]" onClick={() => onOpen("psych")}>Open psychology and full journal</Button>
      </div>
    </div>
  );
}
