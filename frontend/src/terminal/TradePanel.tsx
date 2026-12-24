// Right panel on the Chart tab: the call for the open stock in plain words (what to do, how much money and how many shares,
// and every check of the live rules), and the gate verdict bar at the foot. Counts and refusals come from the backend
// (app/calls/breakout.py, plan_orders), so the panel, the alerts and the test use the same rules. A held stock shows only its
// open trade: the rules never add to one.
import { Check, ChevronRight, CircleDashed, ExternalLink, OctagonX, ShieldCheck, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { BookRead, PhaseResult, PositionCall, ZoneRead } from "../types";
import { mask, useShowMoney } from "../format";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag, PhaseMark, Readiness } from "./bits";
import { TAG_TONE, dayOf, price as fmt, readCall, type Call } from "./call";
import MultibaggerPanel, { Filings } from "./MultibaggerPanel";
import type { ScanRow } from "./scanner";

const ICON = { size: 14, strokeWidth: 1.5 } as const;
const KITE_URL = "https://kite.zerodha.com/";
const count = (n: number) => `${n.toLocaleString("en-IN")} ${n === 1 ? "share" : "shares"}`;

// What stops a buy, in the few words the verdict bar has room for.
const FAILED: Record<string, string> = {
  strong: "not among the strongest stocks", trend: "under its 50-day average", high: "no breakout", volume: "volume too low", close: "weak close",
  tradable: "not a stock the rules buy", nifty: "Nifty 50 not rising",
};
const REFUSED: Record<string, string> = {
  spare: "3 stronger buys come first", held: "already holding it", blocked: "account rule", skip: "price moved too far", no_money: "not enough money", over: "the buy day is over",
};

export default function TradePanel() {
  const { selectedRow: row, scanning, symbol, calls, buys, buysFailed, multibagger } = useDesk();
  const pos = calls.find((c) => c.symbol === symbol);
  const call = row ? readCall(row, buys) : null;

  // On the Multibagger list: its own panel, for the long run. A live buy on the same stock is shown under it, with its own verdict.
  const growth = multibagger?.rows.find((r) => r.symbol === symbol);
  const filings = multibagger?.others[symbol];
  if (growth && !(growth.stage === "dropped" && (pos || row?.checks.length))) {
    const live = !pos && row?.buy && call;
    return (
      <aside className="flex h-full min-h-0 flex-col bg-panel" aria-label="Call panel">
        <div className="min-h-0 flex-1 overflow-auto">
          {pos && <PositionCallCard c={pos} />}
          <MultibaggerPanel key={growth.symbol} g={growth} pos={pos} />
          {live && <div className="border-t border-hairline"><EntryCall call={call} row={row} /></div>}
          {!live && row && <div className="p-3"><ChartReading row={row} /></div>}
        </div>
        {live && <Verdict call={call} row={row} />}
      </aside>
    );
  }

  // No verdict until the scan and its buys have loaded and a stock is open: a "Blocked" shown while loading would be wrong.
  if (!pos && (!symbol || !call)) {
    return (
      <aside className="flex h-full min-h-0 items-center justify-center bg-panel" aria-label="Call panel">
        {row?.buy && buysFailed ? <p role="alert" className="px-6 text-center text-[12px] text-fg-2">Couldn't load the buy. It is tried again every minute.</p>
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
        {pos ? row && <div className="p-3"><ChartReading row={row} /></div> : row && call && <EntryCall call={call} row={row} />}
      </div>
      {!pos && row && call && <Verdict call={call} row={row} />}
    </aside>
  );
}

// Signature element: the gate verdict. Green only when the rules and the account both allow the buy.
function Verdict({ call, row }: { call: Call; row: ScanRow }) {
  const o = call.order, clear = o?.state === "buy", login = o?.state === "login";
  const why = login ? "log in to Kite for the share count" : o ? REFUSED[o.state] : FAILED[row.checks.find((c) => !c.ok)?.key ?? ""] ?? "no call";
  return (
    <div className={cn("shrink-0 border-t px-3 py-2.5", clear ? "border-bull/40 bg-bull-tint" : "border-bear/40 bg-bear-tint")} role="status" aria-live="polite">
      <div className={cn("flex items-center gap-2 text-[13px] font-medium", clear ? "text-bull" : "text-bear")}>
        {clear ? <ShieldCheck {...ICON} /> : <OctagonX {...ICON} />}{clear ? "Gate clear" : `Blocked: ${why}`}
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
      {c.rule && <p className="mt-2 text-[11px] leading-snug text-fg-3">{c.rule === "multibagger" ? "Held for the long run: only a far stop-loss, two weekly closes under its average, or bad news ends it." : c.rule === "old" ? "Opened before the breakout rules: it keeps its own stop-loss and plan." : "Sold by the breakout rules: the stop-loss never moves, and there is no target."}</p>}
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

function EntryCall({ call, row }: { call: Call; row: ScanRow }) {
  const { kite } = useDesk();
  const [showMoney] = useShowMoney();
  const rs = (v: number) => { const t = Math.round(v).toLocaleString("en-IN"); return `₹${showMoney ? t : mask(t)}`; };
  const o = call.order, buying = call.action === "buy" && o;
  const equity = kite?.account_value ?? 0, cash = kite?.funds?.cash;
  const away = (p: number, from: number) => { const v = ((p - from) / from) * 100; return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)}%`; };
  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Entry call">
      <div>
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[14px] font-semibold">{row.symbol}</span>
          <span className="flex shrink-0 items-center gap-2 text-[11px]">
            {row.checks.length > 0 && <Readiness score={row.score} />}
            <span className={cn("inline-flex h-5 items-center rounded-sm border px-1.5 font-medium", TAG_TONE[call.action])}>{call.tag}</span>
          </span>
        </div>
        {buying && (
          <>
            <p className="mt-2 text-[18px] leading-tight font-semibold text-fg">
              Buy {o.amount != null ? <><span className="num">₹{Math.round(o.amount).toLocaleString("en-IN")}</span> worth</> : `at the open on ${dayOf(o.session)}`}
            </p>
            {o.shares != null && <p className="mt-1 text-[14px] leading-snug font-medium text-fg">{count(o.shares)} at the open on {dayOf(o.session)}</p>}
            {o.shares != null && cash != null && <p className="mt-1 text-[12px] leading-snug text-fg-2">You have <span className="num">{rs(cash)}</span> free on Kite.</p>}
            {o.state === "login" && <p className="mt-1 text-[13px] leading-snug text-fg">Log in to Kite to see how much to buy.</p>}
          </>
        )}
        <p className={cn("mt-1.5 text-[13px] leading-snug", buying ? "text-fg-2" : "text-fg")}>{call.say}</p>
      </div>

      {o && (
        <dl className="flex flex-col gap-1.5 text-[12px]" aria-label="Order">
          {row.ltp > 0 && <Row k="Price now" v={fmt(row.ltp)} />}
          <Row k="Breakout close" v={fmt(o.close)} />
          <Row k="Don't pay more than" v={fmt(o.highest)} note={away(o.highest, o.close)} />
          <Row k="Stop-loss" v={fmt(o.stop)} note={away(o.stop, o.close)} tone="text-bear" strong />
          {row.average != null && <Row k="50-day average" v={fmt(row.average)} note="sell rule" />}
          <Row k="Target" v="None" />
        </dl>
      )}

      {buying && o.shares != null && o.amount != null && o.risk != null && o.risk_money != null && (
        <div className="flex flex-col gap-3 border-t border-hairline pt-3">
          <dl className="flex flex-col gap-1.5 text-[12px]" aria-label="Money">
            <Row k="Money needed" v={`₹${Math.round(o.amount).toLocaleString("en-IN")}`} note={equity > 0 ? `${((o.amount * 100) / equity).toFixed(0)}% of account` : undefined} />
            <Row k="Loss at the stop" v={rs(o.risk)} note={equity > 0 ? `${((o.risk * 100) / equity).toFixed(2)}% of account` : undefined} tone="text-bear" />
          </dl>
          <div className="rounded-sm bg-elevated px-2.5 py-2 text-[11px] leading-relaxed text-fg-2" aria-label="How the shares are worked out">
            {equity > 0 && <div className="num">{rs(equity)} × {o.risk_pct}% = {rs(o.risk_money)} risk</div>}
            <div className="num">{rs(o.risk_money)} ÷ ₹{fmt(o.price - o.stop)} a share = {count(Math.floor(o.risk_money / (o.price - o.stop)))}</div>
            {o.cut && <div>Cut to {count(o.shares)} by {o.cut}</div>}
          </div>
        </div>
      )}

      {row.checks.length > 0 && (
        <div>
          <h3 className="mb-1 text-[12px] font-medium text-fg-2">Checks</h3>
          <ul>
            {row.checks.map((c) => (
              <li key={c.key} className="flex gap-2 py-1">
                <StatusIcon s={c.ok ? "ok" : "fail"} />
                <span className="text-[12px] leading-snug text-fg">{c.text}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <ChartReading row={row} />
    </section>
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
