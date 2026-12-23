// Right panel on the Chart tab: the call for the open stock in plain words (what to do, the order, how many shares
// and why), the risk checks, and the gate verdict bar at the foot.
import { useMemo } from "react";
import { Check, ChevronRight, CircleDashed, ExternalLink, OctagonX, ShieldCheck, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { BookRead, PhaseResult, PositionCall, StageSetup, ZoneRead } from "../types";
import { mask, useShowMoney } from "../format";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag, PhaseMark, Readiness } from "./bits";
import type { ScanRow } from "./scanner";

const ICON = { size: 14, strokeWidth: 1.5 } as const;
const KITE_URL = "https://kite.zerodha.com/";
const MIN_RR = 2; // backend StageParams.min_rr: reward to the final target must be at least 2x the risk
const CLOSED: Record<string, string> = { stopped: "hit its stop", final: "reached its final target", t1_then_be: "hit target 1, then breakeven" };
const fmt = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fromBuy = (p: number, buy: number) => { const v = ((p - buy) / buy) * 100; return `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`; };

type Action = "buy" | "limit" | "wait" | "none";
export const ACTION_TAG: Record<Action, { label: string; tone: string }> = {
  buy: { label: "Buy now", tone: "border-bull/40 bg-bull-tint text-bull" },
  limit: { label: "Limit buy", tone: "border-cta/40 bg-cta-tint text-fg" },
  wait: { label: "Wait", tone: "border-warn/40 bg-warn-tint text-warn" },
  none: { label: "No trade", tone: "border-hairline bg-elevated text-fg-2" },
};

export interface Plan {
  action: Action;
  say: string; // the one line of what to do
  buy: number | null; stop: number | null; t1: number | null; target: number | null;
  rr: number | null;
  block: string | null; // what stopped a buy: "Daily in markdown", "Zone broken"
}

// What the setup means today, for a long-only cash delivery account.
export function readPlan(s: StageSetup | null, ltp: number, ph: PhaseResult | null = null, zr: ZoneRead | null = null): Plan {
  const plan = readSetup(s, ltp);
  // The candles at the zone win: once it has closed through, nobody is defending it, so no buy on it.
  if (zr?.hold_buy && (plan.action === "buy" || plan.action === "limit")) {
    if (zr.state === "broken")
      return { ...plan, action: "none", buy: null, rr: null, block: "Zone broken", say: `Don't buy: the zone broke. Wait for a close back above ${fmt(zr.top)}.` };
    // Tested again and again: each bounce used up buyers, so the next visit is likely to break it.
    return { ...plan, action: "none", buy: null, rr: null, block: "Zone worn out",
      say: `Don't buy: the zone has held ${zr.tests ?? 0} tests already, the next visit is likely to break it.` };
  }
  // No new buy while the market phase is against it (Daily markdown or clear distribution, Weekly markdown).
  const block = ph?.buy_block;
  if (block && (plan.action === "buy" || plan.action === "limit")) {
    const head = block.split(": ")[0]; // "Daily in markdown"; the phase lines below give the reason
    return { ...plan, action: "none", buy: null, rr: null, block: head,
      say: `Don't buy: the ${head.replace(" in ", " is in ")}.` };
  }
  // Accumulating near the range low puts the stock on Basing before any setup: say what to wait for.
  const c = ph?.current;
  if (ph?.basing && c && plan.action === "wait") return { ...plan, say: `Accumulating near the range low ${fmt(c.range_low)}. Wait for a dip below it that closes back inside.` };
  return plan;
}

function readSetup(s: StageSetup | null, ltp: number): Plan {
  const none = (say: string, a: Action = "none"): Plan => ({ action: a, say, buy: null, stop: s?.stop ?? null, t1: s?.t1 ?? null, target: s?.final ?? null, rr: null, block: null });
  if (!s) return none("No setup on the daily chart.");
  if (s.direction !== "bullish") return none("Down setup. Cash delivery is long only: don't buy.");
  const rrFrom = (buy: number) => { const t = s.final ?? s.t1; return t != null && s.stop != null && buy > s.stop ? (t - buy) / (buy - s.stop) : null; };
  const order = (action: Action, buy: number, say: string): Plan => ({ action, say, buy, stop: s.stop, t1: s.final != null ? s.t1 : null, target: s.final ?? s.t1, rr: rrFrom(buy), block: null });

  if (s.passed === 7 && s.entry != null && s.stop != null) {
    if (s.outcome && CLOSED[s.outcome]) return none(`This setup already ${CLOSED[s.outcome]}. Wait for the next one.`);
    if (s.outcome === "t1_open") return none("Already past target 1. Too late to enter.");
    const buy = ltp > 0 ? ltp : s.entry; // buying now means paying today's price, not the old fill
    if (buy <= s.stop) return none("Price is below the stop. The setup failed.");
    const rr = rrFrom(buy);
    if (rr != null && rr < MIN_RR) return none(`Price ran up. Reward is now ${rr.toFixed(1)}x the risk, under ${MIN_RR}x: don't chase.`);
    return order("buy", buy, "Buy at today's price, then set the stop-loss on Kite.");
  }
  if (s.plan_ready && s.limit_entry != null) {
    return order("limit", s.limit_entry, "It fills only if price pulls back to it. Set the stop-loss on Kite once it fills.");
  }
  if (s.ote_state === "missed" || s.ote_state === "shallow") return none("Price moved on without pulling back. Missed: don't chase.");
  if (s.ote_state === "invalidated") return none("Price fell through the swing low. The setup failed.");
  return none(plainFail(s), "wait");
}

// The first failed step, in plain words.
function plainFail(s: StageSetup): string {
  switch (s.first_failed) {
    case "bias": return "Trend is not clear on the higher timeframe.";
    case "levels": return "No clear levels to trade against yet.";
    case "time": return "Signal came at the wrong time of day.";
    case "trap": return "Waiting for a dip below support that closes back above it.";
    case "confirmation": return "Waiting for a strong move up after the dip.";
    case "entry": return "Buy zone has no support inside it.";
    case "risk": return `Reward is under ${MIN_RR}x the risk. Skip it.`;
    default: return "Waiting for the setup.";
  }
}

// Liquidity tags in plain words: PWL = previous week low, EQL×2 = equal lows ×2.
const PERIOD: Record<string, string> = { D: "day", W: "week", M: "month" };
export function levelWords(tag: string | null | undefined): string | null {
  if (!tag) return null;
  return tag.split(" + ").map((t) => {
    const p = /^P([DWM])([HL])$/.exec(t);
    if (p) return `previous ${PERIOD[p[1]]} ${p[2] === "H" ? "high" : "low"}`;
    const eq = /^EQ([HL])×(\d+)$/.exec(t);
    if (eq) return `equal ${eq[1] === "H" ? "highs" : "lows"} ×${eq[2]}`;
    return t === "FVG" ? "unfilled gap" : t.toLowerCase();
  }).join(" + ");
}

// The reasons behind the call, one per step, in plain words.
interface Reason { key: string; ok: boolean | null; text: string }
function reasons(s: StageSetup): Reason[] {
  const by = Object.fromEntries(s.stages.map((x) => [x.stage, x.status]));
  const swept = s.levels.find((l) => l.name === "swept level")?.price;
  const z = s.zone;
  const rr = s.r_final ?? s.r_t1;
  const ref = s.entry ?? s.limit_entry;
  const text: Record<string, [string, string]> = { // [passed, failed]
    bias: ["Uptrend on the higher timeframe, price in the cheap half, target above", "Trend not clear on the higher timeframe"],
    levels: [`Key levels marked: ${s.levels.filter((l) => l.name !== "swept level").slice(0, 2).map((l) => fmt(l.price)).join(", ")}`, "No clear levels"],
    trap: [swept != null ? `Dipped below ${s.swept_tag ? `the ${levelWords(s.swept_tag)} ` : ""}${fmt(swept)} and closed back above it` : "Dipped below support and closed back above it",
      s.swept_scope === "internal" ? "Only a minor low was taken, not a real one" : "No dip below support that closed back above"],
    confirmation: ["Strong move up broke the last swing high", "No strong move up after the dip"],
    entry: [z ? `Pulled back into the buy zone ${fmt(z[0])}–${fmt(z[1])}` : "Pulled back into the buy zone",
      s.plan_ready && z ? `Waiting for a pullback to ${fmt(z[0])}–${fmt(z[1])}` : "Buy zone missed or has no support inside"],
    risk: [rr != null ? `Reward ${rr.toFixed(1)}x the risk${ref != null ? ` buying at ${fmt(ref)}` : ""}${s.final_tag ? ` to the ${levelWords(s.final_tag)}` : ""} (${MIN_RR}x needed)` : "Reward meets the minimum", `Reward under ${MIN_RR}x the risk`],
  };
  // Daily candles always pass the time step, so it only shows when it fails. Steps after the first failure aren't
  // checked and stay out, except a ready limit plan, whose reward is already known before the fill.
  const out: Reason[] = [];
  for (const x of s.stages) {
    const [yes, no] = text[x.stage] ?? [x.title, x.title];
    if (x.stage === "entry" && s.plan_ready) out.push({ key: x.stage, ok: null, text: no });
    else if (x.stage === "risk" && s.plan_ready) out.push({ key: x.stage, ok: true, text: yes });
    else if (by[x.stage] === "pass" && x.stage !== "time") out.push({ key: x.stage, ok: true, text: yes });
    else if (by[x.stage] === "fail") out.push({ key: x.stage, ok: false, text: no });
  }
  return out;
}

interface Sizing {
  equity: number; riskPct: number; riskBudget: number; perShare: number; byRisk: number; byCap: number; byCash: number; cash: number; shares: number; capPct: number;
  capital: number; loss: number; profit: number | null; cuts: string[];
}

type Account = "ok" | "loading" | "login" | "error" | "empty";
const ACCOUNT: Record<Account, { blocked: string; detail: string; short: string }> = {
  ok: { blocked: "", detail: "", short: "" },
  loading: { blocked: "", detail: "", short: "–" },
  login: { blocked: "log in to Kite for the share count", detail: "Shares are worked out from your real Kite balance.", short: "Log in to Kite" },
  error: { blocked: "Kite balance could not be read", detail: "Shares are worked out from your real Kite balance. It is tried again every minute.", short: "No Kite balance" },
  empty: { blocked: "no money in the Kite account", detail: "Add funds on Kite to get a share count.", short: "No funds on Kite" },
};

export interface GateRule { key: string; title: string; ok: boolean | null; detail: string; blocked: string } // blocked = verdict text when it fails

// Client-side mirror of the backend RiskGate rules (app/risk/gate.py), so the block reason shows before the trade.
function useCall(row: ScanRow | undefined, held: boolean) {
  const { gate, tilt, guard, model, kite, kiteFailed } = useDesk();
  return useMemo(() => {
    const plan = readPlan(row?.setup ?? null, row?.ltp ?? 0, row?.phaseDetail ?? null, row?.zoneDetail ?? null);
    const fullRisk = gate?.params.risk_pct ?? 1;
    const capPct = gate?.params.max_position_pct ?? 50;
    // Real figures from Kite only. Without them there is no share count, never an assumed account size.
    const equity = kite?.account_value ?? 0;
    const cash = Math.max(0, kite?.funds?.cash ?? 0);
    const account: Account = equity > 0 ? "ok" : !kite && !kiteFailed ? "loading" : kite && !kite.status.connected ? "login"
      : kiteFailed || kite?.account_value == null ? "error" : "empty";
    // Risk per trade: the rule, lowered by the live rollout, the no-sizing-up-after-a-big-win cap and tilt.
    const cuts: string[] = [];
    let riskPct = fullRisk;
    if (model && model.risk_pct_now < riskPct) { riskPct = model.risk_pct_now; cuts.push(`${riskPct}% while the model is new`); }
    if (guard?.max_risk_pct_now != null && guard.max_risk_pct_now < riskPct) { riskPct = guard.max_risk_pct_now; cuts.push("no sizing up after a big win"); }
    const tf = tilt?.status.risk_factor ?? 1;
    if (tf < 1) { riskPct *= tf; cuts.push(`${tf}x today (${tilt?.status.risk_reasons.join("; ") || "tilt"})`); }

    let sizing: Sizing | null = null;
    if (plan.buy != null && plan.stop != null && equity > 0 && plan.buy > plan.stop) {
      const perShare = plan.buy - plan.stop;
      const riskBudget = (equity * riskPct) / 100;
      const byRisk = Math.floor(riskBudget / perShare);
      const byCap = Math.floor((equity * capPct) / 100 / plan.buy);
      const byCash = Math.floor(cash / plan.buy);
      const shares = Math.max(0, Math.min(byRisk, byCap, byCash));
      sizing = {
        equity, riskPct, riskBudget, perShare, byRisk, byCap, byCash, cash, shares, capPct, capital: shares * plan.buy, loss: shares * perShare,
        profit: plan.target != null ? shares * (plan.target - plan.buy) : null, cuts,
      };
    }
    const st = gate?.status, g = guard, t = tilt?.status;
    const ready = plan.action === "buy" || plan.action === "limit";
    const rules: GateRule[] = [
      { key: "setup", title: "Setup ready to buy", ok: ready, blocked: ready ? "" : plan.block ? plan.block : plan.action === "wait" ? "setup not ready" : "no trade on this setup", detail: plan.say },
      { key: "held", title: "Not already holding it", blocked: "already holding it: manage the open trade", ok: !held, detail: held ? "Manage the open position above." : "" },
      { key: "account", title: "Kite balance", blocked: ACCOUNT[account].blocked, ok: account === "ok" ? true : account === "loading" ? null : false, detail: ACCOUNT[account].detail },
      { key: "cash", title: "Free cash for 1 share", blocked: "not enough free cash", ok: sizing ? sizing.byCash > 0 : null,
        detail: sizing && sizing.byCash === 0 ? "Your free cash on Kite is less than the price of one share." : "" },
      { key: "size", title: "At least 1 share fits the risk", blocked: sizing && sizing.byRisk > 0 ? "one share is over the largest-position rule" : "stop too far for the risk allowed", ok: sizing ? Math.min(sizing.byRisk, sizing.byCap) > 0 : null,
        detail: sizing && sizing.byRisk === 0 ? `One share risks ₹${fmt(sizing.perShare)}, more than the ₹${fmt(sizing.riskBudget)} allowed.` : "" },
      { key: "day", title: "Daily loss limit", blocked: "daily loss limit hit", ok: st ? st.day_r > -st.daily_limit_r : null, detail: st ? `${st.day_r.toFixed(2)}R of −${st.daily_limit_r}R today.` : "" },
      { key: "week", title: "Weekly loss limit", blocked: "weekly loss limit hit", ok: st ? st.week_r > -st.weekly_limit_r : null, detail: st ? `${st.week_r.toFixed(2)}R of −${st.weekly_limit_r}R this week.` : "" },
      { key: "pause", title: "No break after losses", blocked: "break after losses", ok: g ? !g.blocked : null, detail: g?.blocked ? g.reason : "" },
      { key: "tilt", title: "No tilt cooldown", blocked: "tilt cooldown", ok: t ? !t.blocked : null,
        detail: t?.blocked ? `${t.reason}${t.cooldown_until ? ` Until ${new Date(t.cooldown_until).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}.` : ""}` : "" },
    ];
    if (st?.blocked && st.reason) rules.push({ key: "limits", title: "Loss limits", blocked: "loss limits", ok: false, detail: st.reason });
    const failed = rules.filter((r) => r.ok === false);
    return { plan, rules, failed, sizing, account };
  }, [gate, tilt, guard, model, kite, kiteFailed, row, held]);
}

export default function TradePanel() {
  const { selectedRow: row, scanning, symbol, calls } = useDesk();
  const pos = calls.find((c) => c.symbol === symbol);
  const call = useCall(row, !!pos);
  const blocked = call.failed.length > 0;
  const n = call.sizing?.shares ?? 0;
  const reading = !blocked && !call.sizing; // the setup is ready and only the Kite balance is still loading
  const login = call.failed[0]?.key === "account" && call.account === "login";

  // No verdict until the scan has loaded and a stock is open: a "Blocked" shown while loading would be wrong.
  if (!pos && (!symbol || (!row && scanning))) {
    return (
      <aside className="flex h-full min-h-0 items-center justify-center bg-panel" aria-label="Call panel">
        {scanning ? <SutraLoader label="Loading call" />
          : <p className="px-6 text-center text-[12px] text-fg-3">Pick a stock to see its call.</p>}
      </aside>
    );
  }

  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Call panel">
      <div className="min-h-0 flex-1 overflow-auto">
        {pos && <PositionCallCard c={pos} />}
        <EntryCall call={call} row={row} symbol={symbol} />
      </div>

      {/* Signature element: the gate verdict. Green only when every rule passes. */}
      <div className={cn("shrink-0 border-t px-3 py-2.5", reading ? "border-hairline bg-elevated" : blocked ? "border-bear/40 bg-bear-tint" : "border-bull/40 bg-bull-tint")} role="status" aria-live="polite">
        <div className={cn("flex items-center gap-2 text-[13px] font-medium", reading ? "text-fg-2" : blocked ? "text-bear" : "text-bull")}>
          {reading ? <CircleDashed {...ICON} /> : blocked ? <OctagonX {...ICON} /> : <ShieldCheck {...ICON} />}
          {reading ? "Reading your Kite balance" : blocked ? `Blocked: ${call.failed[0].blocked}` : "Gate clear"}
        </div>
        {blocked && call.failed[0].key !== "setup" && call.failed[0].detail && (
          <p className="mt-0.5 text-[11px] leading-snug text-fg-2">{call.failed[0].detail}{call.failed.length > 1 ? ` (+${call.failed.length - 1} more)` : ""}</p>
        )}
        {reading ? null : login ? (
          <a href="/api/kite/login" className="mt-2 flex h-7 w-full items-center justify-center rounded-sm bg-cta-fill text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90">Log in to Kite</a>
        ) : blocked ? (
          <button type="button" disabled className="mt-2 h-7 w-full rounded-sm bg-elevated text-[12px] text-fg-3">Don't take this trade</button>
        ) : (
          <a href={KITE_URL} target="_blank" rel="noreferrer"
            className="mt-2 flex h-7 w-full items-center justify-center gap-1.5 rounded-sm bg-cta-fill text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90">
            {call.plan.action === "limit" ? `Place limit buy for ${n} ${n === 1 ? "share" : "shares"} on Kite` : `Buy ${n} ${n === 1 ? "share" : "shares"} on Kite`} <ExternalLink size={12} strokeWidth={1.5} />
          </a>
        )}
      </div>
    </aside>
  );
}

function PositionCallCard({ c }: { c: PositionCall }) {
  const [showMoney] = useShowMoney();
  const pnl = fmt((c.ltp - c.avg_price) * c.quantity);
  return (
    <section className="border-b border-hairline p-3" aria-label="Open position call">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-[13px] font-semibold">You hold {c.quantity}{c.entry_quantity !== c.quantity ? ` of ${c.entry_quantity}` : ""} shares</span>
        <ActionTag a={c.action} />
      </div>
      <p className="text-[13px] font-medium text-fg">{c.headline}</p>
      <p className="mt-0.5 text-[11px] leading-snug text-fg-2">{c.detail}</p>
      <dl className="mt-3 flex flex-col gap-1.5 text-[12px]">
        <Row k={c.adopted ? "Taken over at" : "Bought at"} v={fmt(c.avg_price)} />
        {c.adopted && c.kite_avg_price != null && <Row k="Kite average" v={fmt(c.kite_avg_price)} />}
        <Row k="Price now" v={fmt(c.ltp)} />
        {c.stop != null && <Row k="Stop-loss" v={fmt(c.stop)} note={c.initial_stop != null && c.stop !== c.initial_stop ? `was ${fmt(c.initial_stop)}` : undefined} tone="text-bear" />}
        {c.t1 != null && <Row k="Target 1" v={fmt(c.t1)} note={c.t1_hit ? "hit" : "sell half"} tone="text-bull" />}
        {c.target != null && <Row k="Final target" v={fmt(c.target)} tone="text-bull" />}
        <Row k="Profit now" v={`₹${showMoney ? pnl : mask(pnl)}`} note={c.open_r != null ? `${c.open_r >= 0 ? "+" : ""}${c.open_r.toFixed(2)}R` : undefined}
          tone={c.open_r == null ? undefined : c.open_r >= 0 ? "text-bull" : "text-bear"} />
      </dl>
    </section>
  );
}

function EntryCall({ call, row, symbol }: { call: ReturnType<typeof useCall>; row: ScanRow | undefined; symbol: string }) {
  const [showMoney] = useShowMoney();
  const rs = (v: number) => { const t = Math.round(v).toLocaleString("en-IN"); return `₹${showMoney ? t : mask(t)}`; };
  const { plan: p, sizing: z } = call;
  // A ready setup the gate refuses (loss limit, already held, no cash): say don't buy, not a share count.
  const stopRule = (p.action === "buy" || p.action === "limit") ? call.rules.find((r) => r.ok === false && r.key !== "setup" && r.key !== "account") : undefined;
  const tag = ACTION_TAG[stopRule ? "none" : p.action];
  const s = row?.setup ?? null;
  // Model steps, then the volume profile reads (soft: they never block the buy).
  const why = s ? [...reasons(s), ...(row?.bookDetail?.notes ?? []).map((n) => ({ key: `vp-${n.key}`, ok: n.tone === "good" ? true : n.tone === "bad" ? false : null, text: n.text }))] : [];
  const failed = call.rules.filter((r) => r.key !== "setup" && r.ok === false);
  const order = p.buy != null && p.stop != null;
  const ltp = row?.ltp ?? 0;
  // With no order (wait / no trade) the setup's own levels still show, at its planned 70.5% buy, without shares.
  const ref = order ? p.buy : s?.direction === "bullish" ? (s.entry ?? s.limit_entry) : null;
  const stop = order ? p.stop : s?.stop ?? null;
  const lv = !order && ref != null && stop != null && ref > stop;
  const t1 = order ? p.t1 : s?.final != null ? s.t1 : null;
  const fin = order ? p.target : s ? (s.final ?? s.t1) : null;
  const steps = s?.steps ?? [];
  const rrText = (t: number) => `1 : ${((t - ref!) / (ref! - stop!)).toFixed(1)}`;
  // Win rate at which this reward : risk breaks even: risk / (risk + reward).
  const be = (t: number) => `${Math.round((100 * (ref! - stop!)) / (t - stop!))}%`;

  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Entry call">
      <div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[14px] font-semibold">{symbol} <span className="text-[12px] font-normal text-fg-2">Daily</span></span>
          <span className="flex items-center gap-2 text-[11px]">
            {row && <Readiness score={row.score} />}
            <span className={cn("inline-flex h-5 items-center rounded-sm border px-1.5 font-medium", tag.tone)}>{tag.label}</span>
          </span>
        </div>
        {stopRule ? (
          <>
            <p className="mt-2 text-[18px] leading-tight font-semibold text-fg">Don't buy now</p>
            <p className="mt-1 text-[13px] leading-snug text-fg-2">{stopRule.detail || sentence(stopRule.blocked)}</p>
          </>
        ) : order ? (
          <>
            <p className="mt-2 text-[18px] leading-tight font-semibold text-fg">
              Buy {z ? <><span className="num">₹{Math.round(z.capital).toLocaleString("en-IN")}</span> worth</> : <>at <span className="num">{fmt(p.buy!)}</span></>}
            </p>
            {z && (
              <p className="mt-1 text-[14px] leading-snug font-medium text-fg">
                <span className="num">{z.shares.toLocaleString("en-IN")}</span> {z.shares === 1 ? "share" : "shares"} at <span className="num">{fmt(p.buy!)}</span>
              </p>
            )}
            {z && <p className="mt-1 text-[12px] leading-snug text-fg-2">You have <span className="num">{rs(z.cash)}</span> free on Kite.</p>}
            {!z && call.account === "login" && <p className="mt-1 text-[13px] leading-snug text-fg">Log in to Kite to see how much to buy.</p>}
            <p className="mt-1 text-[13px] leading-snug text-fg-2">{p.action === "limit" ? "Place it as a limit order. " : ""}{p.say}</p>
          </>
        ) : <p className="mt-1.5 text-[13px] leading-snug text-fg">{p.say}</p>}
      </div>

      {row?.phaseDetail?.current && <PhaseBlock ph={row.phaseDetail} />}

      {row?.zoneDetail && <ZoneBlock z={row.zoneDetail} />}

      {row?.bookDetail?.tag && <VolumeBlock b={row.bookDetail} />}

      {(order || lv) && (
        <dl className="flex flex-col gap-1.5 text-[12px]" aria-label="Order">
          {ltp > 0 && <Row k="Price now" v={fmt(ltp)} />}
          {order ? <Row k={p.action === "limit" ? "Limit price" : "Buy at"} v={fmt(ref!)} note={p.action === "buy" ? "today" : undefined} strong />
            : <Row k="Planned buy" v={fmt(ref!)} />}
          {s?.zone && <Row k="Buy zone" v={`${fmt(s.zone[0])}–${fmt(s.zone[1])}`} />}
          <Row k="Stop-loss" v={fmt(stop!)} note={fromBuy(stop!, ref!)} tone="text-bear" />
          <Row k="Risk per share" v={`₹${fmt(ref! - stop!)}`} />
          {t1 != null && <Row k="Target 1" v={fmt(t1)} note={`${fromBuy(t1, ref!)}, sell half`} tone="text-bull" />}
          {t1 != null && steps.map((x) => <Row key={x.price} k={sentenceCase(levelWords(x.tag)!)} v={fmt(x.price)} note={`${fromBuy(x.price, ref!)}, trail stop`} />)}
          {fin != null && <Row k={t1 != null ? "Final target" : "Target"} v={fmt(fin)} note={fromBuy(fin, ref!)} tone="text-bull" strong />}
          {fin != null && s?.final_why && fin === s.final && <dd className="-mt-1 text-right text-[11px] leading-snug text-fg-3">{sentence(s.final_why)}</dd>}
          {t1 != null && <Row k="Risk : Reward, T1" v={rrText(t1)} />}
          {fin != null && <Row k={t1 != null ? "Risk : Reward, final" : "Risk : Reward"} v={rrText(fin)} strong />}
          {fin != null && fin > ref! && <Row k="Break-even win rate" v={be(fin)} note={t1 != null && t1 > ref! ? `T1 ${be(t1)}` : undefined} />}
          {!order && fin != null && ltp > stop! && ltp > ref! && <Row k="Risk : Reward, buying today" v={`1 : ${((fin - ltp) / (ltp - stop!)).toFixed(1)}`} />}
          {order && <Row k="Shares" v={stopRule ? "0" : z ? z.shares.toLocaleString("en-IN") : ACCOUNT[call.account].short} strong={!!z} />}
        </dl>
      )}

      {order && z && z.shares > 0 && !stopRule && (
        <dl className="flex flex-col gap-1.5 border-t border-hairline pt-3 text-[12px]" aria-label="Money">
          <Row k="Money needed" v={`₹${Math.round(z.capital).toLocaleString("en-IN")}`} note={`${((z.capital * 100) / z.equity).toFixed(0)}% of account`} />
          <Row k="Risk (loss at stop)" v={rs(z.loss)} note={`1R, ${((z.loss * 100) / z.equity).toFixed(2)}% of account`} tone="text-bear" />
          {t1 != null && <Row k="Profit at T1" v={rs(z.shares * (t1 - ref!))} note={`+${((t1 - ref!) / (ref! - stop!)).toFixed(1)}R`} tone="text-bull" />}
          {fin != null && <Row k={t1 != null ? "Profit at final" : "Profit at target"} v={rs(z.shares * (fin - ref!))} note={`+${((fin - ref!) / (ref! - stop!)).toFixed(1)}R`} tone="text-bull" />}
        </dl>
      )}

      {order && z && (
        <div className="rounded-sm bg-elevated px-2.5 py-2 text-[11px] leading-relaxed text-fg-2" aria-label="How the shares are worked out">
          <div className="num">{rs(z.equity)} × {+z.riskPct.toFixed(2)}% = {rs(z.riskBudget)} risk</div>
          <div className="num">{rs(z.riskBudget)} ÷ ₹{fmt(z.perShare)} a share = {z.byRisk} shares</div>
          {z.byCash < Math.min(z.byRisk, z.byCap) && <div>Cut to {z.byCash} by your free cash of {rs(z.cash)}</div>}
          {z.byCap < z.byRisk && z.byCap <= z.byCash && <div>Cut to {z.byCap} by the {z.capPct}% largest-position rule</div>}
          {z.cuts.length > 0 && <div className="text-warn">Risk lowered: {z.cuts.join(", ")}</div>}
        </div>
      )}

      {why.length > 0 && (
        <div>
          <div className="label mb-1">Why</div>
          <ul>
            {why.map((r) => (
              <li key={r.key} className="flex gap-2 py-1">
                <StatusIcon s={r.ok === null ? "na" : r.ok ? "ok" : "fail"} />
                <span className={cn("text-[12px] leading-snug", r.ok === false ? "text-bear" : r.ok ? "text-fg" : "text-fg-3")}>{r.text}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <div className="label mb-1">Risk checks</div>
        {failed.length ? (
          <ul>
            {failed.map((r) => (
              <li key={r.key} className="flex gap-2 py-1">
                <StatusIcon s="fail" />
                <div className="min-w-0 text-[12px] leading-snug"><span className="text-bear">{r.title}</span>{r.detail && <span className="block text-[11px] text-fg-3">{r.detail}</span>}</div>
              </li>
            ))}
          </ul>
        ) : <p className="flex gap-2 py-1 text-[12px]"><StatusIcon s="ok" />Loss limits, breaks and tilt all clear</p>}
        <details className="group mt-1">
          <summary className="flex cursor-pointer list-none items-center gap-1 text-[11px] text-fg-3 hover:text-fg-2">
            <ChevronRight size={12} strokeWidth={1.5} className="transition-transform group-open:rotate-90" />All checks and steps
          </summary>
          <ul className="mt-1">
            {call.rules.map((r) => (
              <li key={r.key} className="flex gap-2 py-1">
                <StatusIcon s={r.ok === null ? "na" : r.ok ? "ok" : "fail"} />
                <div className="min-w-0 text-[12px] leading-snug">{r.title}{r.detail && <span className="block text-[11px] text-fg-3">{r.detail}</span>}</div>
              </li>
            ))}
          </ul>
          {row && row.stages.length > 0 && (
            <ol className="mt-2 border-t border-hairline pt-2">
              <li className="mb-1 flex items-center justify-between text-[11px] text-fg-3">Model steps<Readiness score={row.score} /></li>
              {row.stages.map((c) => (
                <li key={c.stage} className="flex gap-2 py-1">
                  <StatusIcon s={c.status} />
                  <div className="min-w-0 text-[12px] leading-snug">{c.title}<span className="block text-[11px] text-fg-3">{c.detail}</span></div>
                </li>
              ))}
            </ol>
          )}
        </details>
      </div>
    </section>
  );
}

const sentenceCase = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
const sentence = (t: string) => sentenceCase(t) + ".";

// Where the stock is in the cycle (Daily, with the Weekly above it) and which side is pushing, one plain line each.
const PUSH = { buyers: "Buyers", sellers: "Sellers", none: "Neither side" } as const;
function PhaseBlock({ ph }: { ph: PhaseResult }) {
  const c = ph.current!;
  const tf = c.interval === "1w" ? "week" : c.interval === "4h" ? "4H candle" : "day";
  return (
    <div className="flex flex-col gap-1.5 text-[12px]" aria-label="Market phase">
      <div className="flex items-baseline gap-2">
        <span className="text-fg-2">Phase</span>
        <span className="num text-[11px] text-fg-3">{c.candles} {tf}{c.candles === 1 ? "" : "s"}</span>
        <PhaseMark className="ml-auto" phase={c.phase} early={c.confidence === "early"} />
      </div>
      <p className="-mt-0.5 text-[11px] leading-snug text-fg-2">{c.reason}</p>
      {ph.higher && (
        <div className="flex items-baseline gap-2">
          <span className="text-fg-2">{ph.higher.interval === "1w" ? "Weekly phase" : "Daily phase"}</span>
          <PhaseMark className="ml-auto" phase={ph.higher.phase} early={ph.higher.confidence === "early"} />
        </div>
      )}
      {ph.aggression && (
        <div className="flex items-baseline gap-2" title={ph.aggression.reason}>
          <span className="text-fg-2">Pushing now</span>
          <span className={cn("ml-auto", ph.aggression.side === "buyers" ? "text-bull" : ph.aggression.side === "sellers" ? "text-bear" : "text-fg")}>{PUSH[ph.aggression.side]}</span>
        </div>
      )}
    </div>
  );
}

// The candles at the call's demand zone: is anyone still defending it? State, one line, then the five questions.
const ZONE_STATE = {
  defended: { label: "Defended", tone: "text-bull" },
  broken: { label: "Broken", tone: "text-bear" },
  testing: { label: "Testing", tone: "text-warn" },
  approaching: { label: "Approaching", tone: "text-fg" },
  waiting: { label: "Waiting", tone: "text-fg-2" },
} as const;
const ZONE_Q = { approach: "Approach", tests: "Tests", wick: "Wick", close: "Close", volume: "Volume", structure: "Higher TF" } as const;
function ZoneBlock({ z }: { z: ZoneRead }) {
  const st = ZONE_STATE[z.state];
  return (
    <div className="flex flex-col gap-1.5 text-[12px]" aria-label="At the zone">
      <div className="flex items-baseline gap-2">
        <span className="text-fg-2">At the zone</span>
        <span className={cn("ml-auto font-medium", st.tone)}>{st.label}</span>
      </div>
      <p className="-mt-0.5 text-[11px] leading-snug text-fg-2"><span className="text-fg">{z.label}</span>. {z.say}</p>
      <dl className="mt-0.5 flex flex-col gap-1">
        {z.questions.map((q) => (
          <div key={q.key} className="grid grid-cols-[14px_56px_1fr] items-start gap-x-1.5" title={q.question}>
            <StatusIcon s={q.tone === "good" ? "pass" : q.tone === "bad" ? "fail" : "na"} />
            <dt className="text-fg-2">{ZONE_Q[q.key]}</dt>
            <dd className={cn("text-[11px] leading-snug", q.tone === "na" ? "text-fg-3" : "text-fg")}>{q.answer}</dd>
          </div>
        ))}
      </dl>
      {z.origin.length > 0 && <p className="text-[11px] leading-snug text-fg-3">{z.origin.join(" ")}</p>}
    </div>
  );
}

// The volume profile in one row: where the buy sits in accepted value (a soft read, never a block), then the levels.
const BOOK_TONE = { good: "text-bull", bad: "text-warn", neutral: "text-fg" } as const;
const MIGRATION = { up: "value moving up", down: "value moving down", balance: "value in balance" } as const;
function VolumeBlock({ b }: { b: BookRead }) {
  const parts = [
    b.val != null && b.vah != null ? `Value ${fmt(b.val)}–${fmt(b.vah)}` : null,
    b.poc != null ? `POC ${fmt(b.poc)}` : null,
    b.migration ? MIGRATION[b.migration] : null,
  ].filter(Boolean);
  return (
    <div className="flex flex-col gap-1.5 text-[12px]" aria-label="Volume profile">
      <div className="flex items-baseline gap-2">
        <span className="text-fg-2">Volume profile</span>
        <span className="num text-[11px] text-fg-3">{b.window} candles</span>
        <span className={cn("ml-auto font-medium", BOOK_TONE[b.tone])}>{b.tag}</span>
      </div>
      {parts.length > 0 && <p className="-mt-0.5 text-[11px] leading-snug text-fg-2">{parts.join(", ")}.</p>}
    </div>
  );
}

function StatusIcon({ s }: { s: "pass" | "fail" | "skipped" | "ok" | "na" }) {
  if (s === "pass" || s === "ok") return <Check {...ICON} className="mt-px shrink-0 text-bull" aria-label="pass" />;
  if (s === "fail") return <X {...ICON} className="mt-px shrink-0 text-bear" aria-label="fail" />;
  return <CircleDashed {...ICON} className="mt-px shrink-0 text-fg-3" aria-label="not checked" />;
}

function Row({ k, v, note, tone, strong }: { k: string; v: string; note?: string; tone?: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline gap-2">
      <dt className="text-fg-2">{k}</dt>
      <dd className="ml-auto flex items-baseline gap-2">
        {note && <span className="num text-[11px] text-fg-3">{note}</span>}
        <span className={cn("num text-fg", strong && "font-semibold", tone)}>{v}</span>
      </dd>
    </div>
  );
}
