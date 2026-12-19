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
import type { ScanRow } from "./scanner";

const ICON = { size: 14, strokeWidth: 1.5 } as const;
const fmt = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export type View = "chart" | "lab" | "mtf" | "backtest" | "risk" | "manage" | "psych" | "orders";

export interface GateRule { key: string; title: string; ok: boolean | null; detail: string; blocked: string } // blocked = verdict text when it fails
interface Sizing { entry: number; stop: number; target: number | null; perShare: number; shares: number; cappedBy: string | null; riskPct: number; positionPct: number; rr: number | null }

// Client-side mirror of the backend RiskGate rules (app/risk/gate.py), so the block reason is visible before an order
// is tried. The backend gate stays the authority: every order still goes through it.
function useGate(row: ScanRow | undefined) {
  const { gate, tilt, psych, plans, funds, model, symbol } = useDesk();
  return useMemo(() => {
    const fullRisk = gate?.params.risk_pct ?? 1;
    // Video 31 rollout: 7-stage trades risk the reduced rollout % until live expectancy matches the backtest.
    const riskCap = model ? Math.min(fullRisk, model.risk_pct_now) : fullRisk;
    const posCap = gate?.params.max_position_pct ?? 50;
    const equity = funds?.equity ?? 0;
    const s = row?.setup;
    let sizing: Sizing | null = null;
    if (s?.entry != null && s.stop != null && equity > 0 && s.entry !== s.stop) {
      const perShare = Math.abs(s.entry - s.stop);
      const byRisk = Math.floor((equity * riskCap) / 100 / perShare);
      const byCap = Math.floor((equity * posCap) / 100 / s.entry);
      const shares = Math.min(byRisk, byCap); // whole shares, rounded down, capped by the position limit (video 20)
      const target = s.final ?? s.t1;
      sizing = {
        entry: s.entry, stop: s.stop, target, perShare, shares, cappedBy: byCap < byRisk ? "position cap" : null,
        riskPct: (shares * perShare * 100) / equity, positionPct: (shares * s.entry * 100) / equity,
        rr: target != null ? Math.abs(target - s.entry) / perShare : null,
      };
    }
    const plan = plans.find((p) => p.symbol === symbol && (p.status === "planned" || p.status === "open"));
    const st = gate?.status, g = psych?.guard, t = tilt?.status;
    const passed = s?.passed ?? 0;
    const rules: GateRule[] = [
      { key: "stages", title: "All 7 stages passed", blocked: s ? `stage ${passed + 1} (${s.first_failed ?? "next"}) failed` : "no 7-stage setup", ok: !!s && passed === 7,
        detail: s ? (passed === 7 ? `Rules version ${row?.rulesVersion}.` : `${passed} of 7: ${s.first_failed ?? "next stage"} failed. ${s.blocker ?? ""}`) : "No sweep to evaluate on 1D." },
      { key: "plan", title: "Written trade plan, locked before entry", blocked: "no written trade plan", ok: !!plan,
        detail: plan ? `${plan.id} ${plan.status}${plan.locked ? ", locked" : ""}: entry ${fmt(plan.entry)}, stop ${fmt(plan.stop)}${plan.stages_passed != null ? `, ${plan.stages_passed}/7 stages` : ""}.`
          : `No planned trade for ${symbol}. Write one in Trade management.` },
      { key: "risk", title: `Risk ≤ ${riskCap}% of equity`, blocked: `risk above ${riskCap}%`, ok: sizing ? sizing.riskPct <= riskCap + 1e-9 : null,
        detail: sizing ? `${sizing.riskPct.toFixed(2)}% at ${sizing.shares} shares.${riskCap < fullRisk ? ` Rollout risk (full ${fullRisk}%).` : ""}` : "Needs an entry and a stop." },
      { key: "cap", title: `Position ≤ ${posCap}% of equity`, blocked: `position above ${posCap}%`, ok: sizing ? sizing.positionPct <= posCap + 1e-9 : null,
        detail: sizing ? `${sizing.positionPct.toFixed(1)}% in one position${sizing.cappedBy ? ", shares cut to the cap (risk below 1R)" : ""}.` : "Needs an entry and a stop." },
      { key: "day", title: "Daily loss limit", blocked: "daily loss limit hit", ok: st ? st.day_r > -st.daily_limit_r : null, detail: st ? `${st.day_r.toFixed(2)}R of −${st.daily_limit_r}R.` : "…" },
      { key: "week", title: "Weekly loss limit", blocked: "weekly loss limit hit", ok: st ? st.week_r > -st.weekly_limit_r : null, detail: st ? `${st.week_r.toFixed(2)}R of −${st.weekly_limit_r}R.` : "…" },
      { key: "pause", title: "Break after losses", blocked: "break after losses", ok: g ? !g.blocked : null,
        detail: g?.blocked ? g.reason : `${g?.losses_in_a_row_today ?? 0} losses in a row today, ${g?.new_trades_today ?? 0} new trades.` },
      { key: "tilt", title: "No tilt cooldown", blocked: "tilt cooldown", ok: t ? !t.blocked : null,
        detail: t?.blocked ? t.reason : `Tilt score ${t?.tilt_score ?? 0} of 7${t?.cooldown_until ? `, cooldown until ${new Date(t.cooldown_until).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}` : ""}.` },
    ];
    if (st?.blocked && st.reason) rules.push({ key: "limits", title: "Loss limits", blocked: "loss limits", ok: false, detail: st.reason });
    const failed = rules.filter((r) => r.ok === false);
    return { rules, failed, sizing, plan, equity, riskCap, fullRisk, model };
  }, [gate, tilt, psych, plans, funds, model, symbol, row]);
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
          {blocked ? `Blocked: ${g.failed[0].blocked}` : "Gate clear"}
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

function StatusIcon({ s }: { s: "pass" | "fail" | "skipped" | "ok" | "na" }) {
  if (s === "pass" || s === "ok") return <Check {...ICON} className="mt-px shrink-0 text-bull" aria-label="pass" />;
  if (s === "fail") return <X {...ICON} className="mt-px shrink-0 text-bear" aria-label="fail" />;
  return <CircleDashed {...ICON} className="mt-px shrink-0 text-fg-3" aria-label="not checked" />;
}

function Stages({ row }: { row: ScanRow | undefined }) {
  if (!row) return <p className="p-3 text-[12px] text-fg-3">Scanning this symbol…</p>;
  const st = row.setup;
  return (
    <div className="p-3">
      <div className="mb-3 flex items-center justify-between">
        <div>
          <div className="text-[13px] font-semibold">{row.symbol} <span className="font-normal text-fg-2">1D</span></div>
          <div className="text-[11px] text-fg-3">
            7-stage model, rules <span className="num">{row.rulesVersion}</span>
            {st && <>, last sweep <span className={st.direction === "bullish" ? "text-bull" : "text-bear"}>{st.direction}</span></>}
          </div>
        </div>
        <Readiness score={row.score} />
      </div>
      {row.stages.length ? (
        <ol className="flex flex-col">
          {row.stages.map((c) => (
            <li key={c.stage} className="flex gap-2 border-t border-hairline py-2">
              <StatusIcon s={c.status} />
              <div className="min-w-0">
                <div className={cn("text-[12px]", c.status === "pass" ? "text-fg" : c.status === "fail" ? "text-bear" : "text-fg-3")}>{c.title}</div>
                <div className="text-[11px] leading-snug text-fg-3">{c.detail}</div>
              </div>
            </li>
          ))}
        </ol>
      ) : <p className="text-[12px] text-fg-3">No liquidity sweep on this chart yet, so there is nothing to run through the stages.</p>}
      {row.blocker && row.score < 7 && <p className="mt-2 rounded-sm bg-warn-tint px-2 py-1.5 text-[11px] text-warn">{row.blocker}</p>}
      {st?.entry != null && st.stop != null && (
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12px]">
          <Row k="Entry" v={fmt(st.entry)} />
          <Row k="Stop" v={fmt(st.stop)} tone="text-bear" />
          {st.t1 != null && <Row k="T1" v={`${fmt(st.t1)}${st.r_t1 != null ? ` (${st.r_t1.toFixed(1)}R)` : ""}`} tone="text-bull" />}
          {st.final != null && <Row k="Final" v={`${fmt(st.final)}${st.r_final != null ? ` (${st.r_final.toFixed(1)}R)` : ""}`} tone="text-bull" />}
        </dl>
      )}
      <p className="mt-3 text-[11px] text-fg-3">Analysis only, no orders. Full panel and backtest in Chart lab.</p>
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
      ) : <p className="text-[12px] text-fg-3">The 7-stage setup on 1D has no entry and stop yet.</p>}
      <p className="mt-1.5 text-[11px] text-fg-3">
        Sized at <span className="num">{g.riskCap}%</span> of equity{g.equity ? <> <span className="num">₹{g.equity.toLocaleString("en-IN")}</span></> : null}, whole shares, capped at the position limit. Levels from the 7-stage setup.
        {g.model && !g.model.full_risk && <> {g.model.note}</>}
      </p>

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
