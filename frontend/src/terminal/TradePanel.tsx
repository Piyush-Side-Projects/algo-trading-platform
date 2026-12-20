// Right panel: [Call] | [7-Stage], with the gate verdict bar always at the foot.
import { useMemo } from "react";
import { Check, CircleDashed, ExternalLink, Loader2, OctagonX, ShieldCheck, X } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import type { PositionCall } from "../types";
import { mask, useShowMoney } from "../format";
import { useDesk } from "./desk";
import { ActionTag, Readiness } from "./bits";
import type { ScanRow } from "./scanner";

const ICON = { size: 14, strokeWidth: 1.5 } as const;
const fmt = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const KITE_URL = "https://kite.zerodha.com/";

export interface GateRule { key: string; title: string; ok: boolean | null; detail: string; blocked: string } // blocked = verdict text when it fails
interface Sizing {
  entry: number; stop: number; t1: number | null; target: number | null; perShare: number; shares: number; cappedBy: string | null;
  riskPct: number; riskAmount: number; positionPct: number; capital: number; rr: number | null;
}

// Client-side mirror of the backend RiskGate rules (app/risk/gate.py), so the block reason shows before the trade.
function useGate(row: ScanRow | undefined, held: boolean) {
  const { gate, tilt, guard, funds, model } = useDesk();
  return useMemo(() => {
    const fullRisk = gate?.params.risk_pct ?? 1;
    // 7-stage trades risk the reduced rollout % until live expectancy matches the backtest.
    const riskCap = model ? Math.min(fullRisk, model.risk_pct_now) : fullRisk;
    const posCap = gate?.params.max_position_pct ?? 50;
    const equity = funds?.equity ?? 0;
    const s = row?.setup;
    let sizing: Sizing | null = null;
    if (s?.entry != null && s.stop != null && equity > 0 && s.entry !== s.stop) {
      const perShare = Math.abs(s.entry - s.stop);
      const byRisk = Math.floor((equity * riskCap) / 100 / perShare);
      const byCap = Math.floor((equity * posCap) / 100 / s.entry);
      const shares = Math.min(byRisk, byCap); // whole shares, rounded down, capped by the position limit
      const target = s.final ?? s.t1;
      sizing = {
        entry: s.entry, stop: s.stop, t1: s.final != null ? s.t1 : null, target, perShare, shares, cappedBy: byCap < byRisk ? "position cap" : null,
        riskPct: (shares * perShare * 100) / equity, riskAmount: shares * perShare, positionPct: (shares * s.entry * 100) / equity,
        capital: shares * s.entry, rr: target != null ? Math.abs(target - s.entry) / perShare : null,
      };
    }
    const st = gate?.status, g = guard, t = tilt?.status;
    const passed = s?.passed ?? 0;
    const rules: GateRule[] = [
      { key: "stages", title: "All 7 stages passed", blocked: s ? `stage ${passed + 1} (${s.first_failed ?? "next"}) failed` : "no 7-stage setup", ok: !!s && passed === 7,
        detail: s ? (passed === 7 ? `Rules version ${row?.rulesVersion}.` : `${passed} of 7: ${s.first_failed ?? "next stage"} failed. ${s.blocker ?? ""}`) : "No sweep to evaluate on 1D." },
      { key: "long", title: "Long setup (cash delivery)", blocked: "short setup: cash delivery is long only", ok: s ? s.direction === "bullish" : null,
        detail: s ? (s.direction === "bullish" ? "Buy setup." : "Bearish setup: no overnight shorts in cash delivery.") : "…" },
      { key: "held", title: "No open position in this symbol", blocked: "already holding it: manage the open trade", ok: !held,
        detail: held ? "The position's call is above." : "Nothing held." },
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
    return { rules, failed, sizing, equity, riskCap, fullRisk, model };
  }, [gate, tilt, guard, funds, model, row, held]);
}

export default function TradePanel() {
  const { scanner, scanning, symbol, calls } = useDesk();
  const row = scanner.find((r) => r.symbol === symbol);
  const pos = calls.find((c) => c.symbol === symbol);
  const g = useGate(row, !!pos);
  const blocked = g.failed.length > 0;

  // No verdict until the scan has loaded and a stock is open: a "Blocked" shown while loading would be wrong.
  if (!pos && (!symbol || (!row && scanning))) {
    return (
      <aside className="flex h-full min-h-0 items-center justify-center bg-panel" aria-label="Call panel">
        {scanning ? <Loader2 size={16} strokeWidth={1.5} className="animate-spin text-fg-3" aria-label="Loading call" />
          : <p className="px-6 text-center text-[12px] text-fg-3">Pick a stock to see its call.</p>}
      </aside>
    );
  }

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Call panel">
      <Tabs defaultValue="call" className="min-h-0 flex-1 gap-0">
        <TabsList variant="line" className="h-9 w-full shrink-0 justify-start rounded-none border-b border-hairline px-1">
          <TabsTrigger value="call" className="flex-none px-2.5 text-[12px]">Call</TabsTrigger>
          <TabsTrigger value="stages" className="flex-none px-2.5 text-[12px]">7-Stage</TabsTrigger>
        </TabsList>
        <TabsContent value="call" className="min-h-0 overflow-auto">
          {pos && <PositionCallCard c={pos} />}
          <EntryCall g={g} row={row} symbol={symbol} />
        </TabsContent>
        <TabsContent value="stages" className="min-h-0 overflow-auto"><Stages row={row} /></TabsContent>
      </Tabs>

      {/* Signature element: the gate verdict. Green only when every rule passes. */}
      <div className={cn("shrink-0 border-t px-3 py-2.5", blocked ? "border-bear/40 bg-bear-tint" : "border-bull/40 bg-bull-tint")} role="status" aria-live="polite">
        <div className={cn("flex items-center gap-2 text-[13px] font-medium", blocked ? "text-bear" : "text-bull")}>
          {blocked ? <OctagonX {...ICON} /> : <ShieldCheck {...ICON} />}
          {blocked ? `Blocked: ${g.failed[0].blocked}` : "Gate clear"}
        </div>
        {blocked && <p className="mt-0.5 text-[11px] leading-snug text-fg-2">{g.failed[0].detail}{g.failed.length > 1 ? ` (+${g.failed.length - 1} more)` : ""}</p>}
        {blocked ? (
          <button type="button" disabled className="mt-2 h-7 w-full rounded-sm bg-elevated text-[12px] text-fg-3">Don't take this trade</button>
        ) : (
          <a href={KITE_URL} target="_blank" rel="noreferrer"
            className="mt-2 flex h-7 w-full items-center justify-center gap-1.5 rounded-sm bg-cta-fill text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90">
            Buy {g.sizing?.shares ?? ""} on Kite <ExternalLink size={12} strokeWidth={1.5} />
          </a>
        )}
      </div>
    </aside>
  );
}


function PositionCallCard({ c }: { c: PositionCall }) {
  const [showMoney] = useShowMoney();
  return (
    <section className="border-b border-hairline p-3" aria-label="Open position call">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-[13px] font-semibold">Open position{c.adopted && <span className="font-normal text-fg-2"> held before the app</span>}</span>
        <ActionTag a={c.action} />
      </div>
      <p className="text-[13px] font-medium text-fg">{c.headline}</p>
      <p className="mt-0.5 text-[11px] leading-snug text-fg-2">{c.detail}</p>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12px]">
        <Row k="Held" v={`${c.quantity}${c.entry_quantity !== c.quantity ? ` of ${c.entry_quantity}` : ""}`} />
        <Row k="Open" v={c.open_r != null ? `${c.open_r >= 0 ? "+" : ""}${c.open_r.toFixed(2)}R` : "–"} tone={c.open_r == null ? undefined : c.open_r >= 0 ? "text-bull" : "text-bear"} />
        <Row k={c.adopted ? "Taken over at" : "Avg"} v={fmt(c.avg_price)} />
        {c.adopted && c.kite_avg_price != null && <Row k="Kite avg" v={fmt(c.kite_avg_price)} />}
        <Row k="LTP" v={fmt(c.ltp)} />
        {c.stop != null && <Row k="Stop" v={fmt(c.stop)} tone="text-bear" />}
        {c.initial_stop != null && c.stop !== c.initial_stop && <Row k="Initial stop" v={fmt(c.initial_stop)} />}
        {c.t1 != null && <Row k="T1" v={`${fmt(c.t1)}${c.t1_hit ? " hit" : ""}`} tone="text-bull" />}
        {c.target != null && <Row k="Target" v={fmt(c.target)} tone="text-bull" />}
        <Row k="P&L" v={`₹${showMoney ? fmt((c.ltp - c.avg_price) * c.quantity) : mask(fmt((c.ltp - c.avg_price) * c.quantity))}`} />
      </dl>
    </section>
  );
}

function EntryCall({ g, row, symbol }: { g: ReturnType<typeof useGate>; row: ScanRow | undefined; symbol: string }) {
  const [showMoney] = useShowMoney();
  const rs = (n: number) => { const t = Math.round(n).toLocaleString("en-IN"); return `₹${showMoney ? t : mask(t)}`; };
  const s = g.sizing;
  const ready = g.failed.length === 0;
  return (
    <section className="p-3" aria-label="Entry call">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-[13px] font-semibold">Entry call <span className="font-normal text-fg-2">{symbol} 1D</span></span>
        {row && <Readiness score={row.score} />}
      </div>
      <p className={cn("text-[12px]", ready ? "text-bull" : "text-fg-2")}>
        {ready ? "Ready: buy in the entry zone with the stop below." : row?.list === "opportunity" ? "In the entry zone, but a gate rule blocks it." : row?.list === "radar" ? "On radar: waiting for the setup to complete." : "No setup yet."}
      </p>
      {s ? (
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12px]">
          <Row k="Entry" v={fmt(s.entry)} />
          <Row k="Stop" v={fmt(s.stop)} tone="text-bear" />
          {s.t1 != null && <Row k="T1 (half)" v={fmt(s.t1)} tone="text-bull" />}
          <Row k="Target" v={s.target != null ? fmt(s.target) : "–"} tone="text-bull" />
          <Row k="Size" v={`${s.shares} sh`} />
          <Row k="R:R" v={s.rr != null ? `1:${s.rr.toFixed(1)}` : "–"} />
          <Row k="Risk" v={`${rs(s.riskAmount)} (${s.riskPct.toFixed(2)}%)`} />
          <Row k="Capital" v={rs(s.capital)} />
        </dl>
      ) : null}
      {s && g.model && !g.model.full_risk && <p className="mt-1.5 text-[11px] text-warn">{g.model.note}</p>}

      <div className="mt-4 mb-1 text-[12px] font-medium text-fg-2">Gate rules</div>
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
    </section>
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
      ) : <p className="text-[12px] text-fg-3">No sweep yet</p>}
      {row.blocker && row.score < 7 && <p className="mt-2 rounded-sm bg-warn-tint px-2 py-1.5 text-[11px] text-warn">{row.blocker}</p>}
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
