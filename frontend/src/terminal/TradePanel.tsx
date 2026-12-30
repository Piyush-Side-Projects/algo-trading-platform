// Right panel on the Chart tab: the open trade or the call for the open stock (PickPanel.tsx), and the gate verdict bar at the
// foot. Every stock reads in the same order, see PanelParts.tsx. Counts and refusals come from the backend (app/picks/orders.py),
// so the panel and the alerts say the same. A held stock shows its open trade: the rules never add to one.
import type { ReactNode } from "react";
import { ExternalLink, OctagonX, ShieldCheck } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PositionCall } from "../types";
import { mask, useShowMoney } from "../format";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag } from "./bits";
import { price as fmt, readCall, type Call } from "./call";
import MultibaggerPanel, { Filings } from "./MultibaggerPanel";
import { Background, Head, More, Row, WhereSection, WhySection, ratio } from "./PanelParts";
import PickPanel, { CompanySection } from "./PickPanel";
import { heldTarget, rewardOf } from "./plan";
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
          {pos && <Held c={pos} row={row} company={growth.name} />}
          <MultibaggerPanel key={growth.symbol} g={growth} pos={pos} row={row} />
        </div>
        {!pos && call && <Verdict call={call} />}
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
        {pos ? <Held c={pos} row={row} company={row?.name}>{filings && <Filings symbol={symbol} items={filings} />}{row && <CompanySection row={row} />}</Held>
          : row && call && <PickPanel call={call} row={row} filings={filings} />}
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
          {o.ask && !o.closing ? `Set the order for ${count(o.shares ?? 0)}` : `Buy ${count(o.shares ?? 0)}`} on Kite <ExternalLink size={12} strokeWidth={1.5} />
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

function Held({ c, row, company, children }: { c: PositionCall; row?: ScanRow; company?: string | null; children?: ReactNode }) {
  const [showMoney] = useShowMoney();
  const pnl = fmt((c.ltp - c.avg_price) * c.quantity), target = heldTarget(row?.reading ?? null, c);
  const left = target && c.stop !== null ? rewardOf(target.price, c.ltp, c.stop) : null;
  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Open position call">
      <Head name={c.symbol} company={company} tag={<ActionTag a={c.action} />} ltp={c.ltp} changePct={row?.changePct} />
      <div>
        <p className="text-[13px] font-medium text-fg">{c.headline}</p>
        <p className="mt-0.5 text-[12px] leading-snug text-fg-2">{c.detail}</p>
      </div>
      <dl className="flex flex-col gap-2 text-[13px]" aria-label="Prices">
        <Row k="You hold" v={`${c.quantity}${c.entry_quantity !== c.quantity ? ` of ${c.entry_quantity}` : ""} ${c.quantity === 1 ? "share" : "shares"}`} />
        <Row k={c.adopted ? "Taken over at" : "Bought at"} v={fmt(c.avg_price)} />
        {c.adopted && c.kite_avg_price != null && <Row k="Kite average" v={fmt(c.kite_avg_price)} />}
        <Row k="Profit now" v={`₹${showMoney ? pnl : mask(pnl)}`} note={c.open_r != null ? `${c.open_r >= 0 ? "+" : ""}${c.open_r.toFixed(2)}R` : undefined}
          tone={c.ltp >= c.avg_price ? "text-bull" : "text-bear"} />
        <Row k="Stop-loss" v={c.stop != null ? fmt(c.stop) : "None"} note={c.stop != null && c.initial_stop != null && c.stop !== c.initial_stop ? `was ${fmt(c.initial_stop)}` : undefined} tone={c.stop != null ? "text-bear" : undefined} />
        {c.average != null && <Row k={c.rule === "multibagger" ? "40-week average" : "50-day average"} v={fmt(c.average)} />}
        {c.t1 != null && <Row k="Target 1" v={fmt(c.t1)} note={c.t1_hit ? "hit" : "sell half"} tone="text-bull" />}
        <Row k={c.t1 != null ? "Final target" : "Target"} v={target ? fmt(target.price) : "None"} note={target && target.from !== "its plan" ? "guide" : undefined} title={target?.from} tone={target ? "text-bull" : undefined} />
        <Row k="Risk to reward from here" v={ratio(left)} strong />
      </dl>
      {row && <><WhereSection row={row} ltp={c.ltp} /><WhySection row={row} ltp={c.ltp} /><Background row={row} ltp={c.ltp} /></>}
      {children}
      {c.rule && <More title="When it is sold"><p className="text-[12px] leading-snug text-fg">{SOLD_BY[c.rule]}</p></More>}
    </section>
  );
}
