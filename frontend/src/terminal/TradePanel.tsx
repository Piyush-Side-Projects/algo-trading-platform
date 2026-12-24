// Right panel on the Chart tab: the open trade or the call for the open stock (PickPanel.tsx), and the gate verdict bar at the
// foot. Counts and refusals come from the backend (app/picks/orders.py), so the panel and the alerts say the same. A held stock
// shows its open trade: the rules never add to one.
import { Check, ChevronRight, CircleDashed, ExternalLink, OctagonX, ShieldCheck, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { BookRead, PhaseResult, PositionCall, ZoneRead } from "../types";
import { mask, useShowMoney } from "../format";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag, PhaseMark } from "./bits";
import { price as fmt, readCall, type Call } from "./call";
import MultibaggerPanel, { Filings } from "./MultibaggerPanel";
import PickPanel, { CompanySection } from "./PickPanel";
import type { ScanRow } from "./scanner";

const ICON = { size: 14, strokeWidth: 1.5 } as const;
const KITE_URL = "https://kite.zerodha.com/";
const count = (n: number) => `${n.toLocaleString("en-IN")} ${n === 1 ? "share" : "shares"}`;

export default function TradePanel() {
  const { selectedRow: row, scanning, symbol, calls, buys, buysFailed, multibagger } = useDesk();
  const pos = calls.find((c) => c.symbol === symbol);
  const call = row ? readCall(row, buys) : null;

  // On the older Multibagger list and not picked by the live setup: its own panel, for the long run.
  const growth = multibagger?.rows.find((r) => r.symbol === symbol);
  const filings = growth?.news.length ? growth.news : multibagger?.others[symbol];
  if (growth && !row?.pick && !row?.notice && !(growth.stage === "dropped" && pos)) {
    return (
      <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Call panel">
        <div className="min-h-0 flex-1 overflow-auto">
          {pos && <PositionCallCard c={pos} />}
          <MultibaggerPanel key={growth.symbol} g={growth} pos={pos} />
          {row && <div className="p-3"><ChartReading row={row} /></div>}
        </div>
      </aside>
    );
  }

  // No verdict until the scan and its buys have loaded and a stock is open: a "Blocked" shown while loading would be wrong.
  if (!pos && (!symbol || !call)) {
    return (
      <aside className="flex h-full min-h-0 items-center justify-center bg-panel" aria-label="Call panel">
        {row?.list === "opportunity" && buysFailed ? <p role="alert" className="px-6 text-center text-[12px] text-fg-2">Couldn't load the buy. It is tried again every minute.</p>
          : scanning || symbol ? <SutraLoader label="Loading call" />
          : <p className="px-6 text-center text-[12px] text-fg-3">Pick a stock to see its call.</p>}
      </aside>
    );
  }
  return (
    <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Call panel">
      <div className="min-h-0 flex-1 overflow-auto">
        {pos && <PositionCallCard c={pos} />}
        {pos && filings && <section className="border-b border-hairline p-3"><Filings symbol={symbol} items={filings} /></section>}
        {row && call && (pos ? <CompanySection row={row} /> : <PickPanel call={call} row={row} filings={filings} />)}
        {row && <div className="p-3 pt-0"><ChartReading row={row} /></div>}
      </div>
      {!pos && call && <Verdict call={call} />}
    </aside>
  );
}

// Signature element: the gate verdict. Green only when the rules and the account both allow the buy.
function Verdict({ call }: { call: Call }) {
  const o = call.order, clear = o?.state === "buy", login = o?.state === "login";
  return (
    <div className={cn("shrink-0 border-t px-3 py-2.5", clear ? "border-bull/40 bg-bull-tint" : "border-bear/40 bg-bear-tint")} role="status" aria-live="polite">
      <div className={cn("flex items-center gap-2 text-[13px] font-medium", clear ? "text-bull" : "text-bear")}>
        {clear ? <ShieldCheck {...ICON} /> : <OctagonX {...ICON} />}{clear ? "Gate clear" : `Blocked: ${call.block}`}
      </div>
      {login ? (
        <a href="/api/kite/login" className="mt-2 flex h-7 w-full items-center justify-center rounded-sm bg-cta-fill text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90">Log in to Kite</a>
      ) : clear ? (
        <a href={KITE_URL} target="_blank" rel="noreferrer"
          className="mt-2 flex h-7 w-full items-center justify-center gap-1.5 rounded-sm bg-cta-fill text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90">
          Buy {count(o.shares ?? 0)} on Kite <ExternalLink size={12} strokeWidth={1.5} />
        </a>
      ) : <button type="button" disabled className="mt-2 h-7 w-full rounded-sm bg-elevated text-[12px] text-fg-3">Don't take this trade</button>}
    </div>
  );
}

const SOLD_BY: Record<NonNullable<PositionCall["rule"]>, string> = {
  strong: "Sold by the first of four: the stop-loss, 25% under its best close, 3 months without 5% profit, or a yearly profit that stops growing.",
  notice: "A short trade: sold at the target, the stop-loss, or on the fifth session.",
  breakout: "Bought on the older breakout rules and sold by them: the stop-loss never moves, and there is no target.",
  multibagger: "Held for the long run: only a far stop-loss, two weekly closes under its average, or bad news ends it.",
  old: "Opened before the breakout rules: it keeps its own stop-loss and plan.",
};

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
        {c.average != null && <Row k={c.rule === "multibagger" ? "40-week average" : "50-day average"} v={fmt(c.average)} />}
        {c.t1 != null && <Row k="Target 1" v={fmt(c.t1)} note={c.t1_hit ? "hit" : "sell half"} tone="text-bull" />}
        {c.target != null && <Row k="Final target" v={fmt(c.target)} tone="text-bull" />}
        <Row k="Profit now" v={`₹${showMoney ? pnl : mask(pnl)}`} note={c.open_r != null ? `${c.open_r >= 0 ? "+" : ""}${c.open_r.toFixed(2)}R` : undefined}
          tone={c.open_r == null ? undefined : c.open_r >= 0 ? "text-bull" : "text-bear"} />
      </dl>
      {c.rule && <p className="mt-2 text-[11px] leading-snug text-fg-3">{SOLD_BY[c.rule]}</p>}
    </section>
  );
}

function ChartReading({ row }: { row: ScanRow }) {
  if (!row.phaseDetail?.current && !row.zoneDetail && !row.bookDetail?.tag) return null;
  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-1 text-[12px] text-fg-2 hover:text-fg">
        <ChevronRight size={12} strokeWidth={1.5} className="transition-transform group-open:rotate-90" />Chart reading, not part of the rules
      </summary>
      <div className="mt-3 flex flex-col gap-4">
        {row.phaseDetail?.current && <PhaseBlock ph={row.phaseDetail} />}
        {row.zoneDetail && <ZoneBlock z={row.zoneDetail} />}
        {row.bookDetail?.tag && <VolumeBlock b={row.bookDetail} />}
      </div>
    </details>
  );
}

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

export function StatusIcon({ s }: { s: "pass" | "fail" | "skipped" | "ok" | "na" }) {
  if (s === "pass" || s === "ok") return <Check {...ICON} className="mt-px shrink-0 text-bull" aria-label="pass" />;
  if (s === "fail") return <X {...ICON} className="mt-px shrink-0 text-bear" aria-label="fail" />;
  return <CircleDashed {...ICON} className="mt-px shrink-0 text-fg-3" aria-label="not checked" />;
}

export function Row({ k, v, note, tone, strong }: { k: string; v: string; note?: string; tone?: string; strong?: boolean }) {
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
