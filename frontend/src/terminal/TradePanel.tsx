// Right panel on the Chart tab. Every stock reads the same way, top to bottom (PanelParts.tsx): name, signal and status, what it
// waits for, prices with target and reward to risk, phase, chart analysis; the gate verdict bar is at the foot. Counts and
// refusals come from the backend (app/calls/breakout.py, plan_orders), so the panel, the alerts and the test use the same rules.
// A held stock shows only its open trade: the rules never add to one.
import type { ReactNode } from "react";
import { ExternalLink, OctagonX, ShieldCheck } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PositionCall } from "../types";
import { mask, useShowMoney } from "../format";
import { LEAD_VOLUME } from "../components/indicators";
import { useDesk } from "./desk";
import { SutraLoader } from "../brand/SutraMark";
import { ActionTag, Readiness } from "./bits";
import { TAG_TONE, dayOf, price as fmt, readCall, type Call } from "./call";
import MultibaggerPanel, { Filings } from "./MultibaggerPanel";
import { ChartAnalysis, CheckList, Head, More, PlanRows, Row, Tag, ratio } from "./PanelParts";
import { TRADE_EXTENSION, heldTarget, planOf, rewardOf } from "./plan";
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
          {pos && <Held c={pos} row={row} company={growth.name} short />}
          <MultibaggerPanel key={growth.symbol} g={growth} pos={pos} row={row} />
          {live && <div className="border-t border-hairline"><EntryCall call={call} row={row} short /></div>}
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
        {pos ? <Held c={pos} row={row}>{filings && <Filings symbol={symbol} items={filings} />}</Held> : row && call && <EntryCall call={call} row={row} />}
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
        {clear ? <ShieldCheck {...ICON} /> : <OctagonX {...ICON} />}{clear ? "Gate clear" : `Don't buy: ${why}`}
      </div>
      {login ? (
        <a href="/api/kite/login" className="mt-2 flex h-7 w-full items-center justify-center rounded-sm bg-cta-fill text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90">Log in to Kite</a>
      ) : clear ? (
        <a href={KITE_URL} target="_blank" rel="noreferrer"
          className="mt-2 flex h-7 w-full items-center justify-center gap-1.5 rounded-sm bg-cta-fill text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90">
          Buy {count(o.shares ?? 0)} on Kite <ExternalLink size={12} strokeWidth={1.5} />
        </a>
      ) : null}
    </div>
  );
}

const MANAGED = {
  multibagger: "Held for the long run, past the target too: only the stop-loss, two weekly closes under its average, or bad news ends it.",
  old: "Opened before the breakout rules, so it keeps its own stop-loss and plan.",
  breakout: "The target is a guide. The rules keep the stock past it and sell under its 50-day average when it is also weak against the market.",
} as const;

// A held stock. `short`: its Multibagger part follows below, with the phase and the chart analysis.
function Held({ c, row, company, short, children }: { c: PositionCall; row?: ScanRow; company?: string | null; short?: boolean; children?: ReactNode }) {
  const [showMoney] = useShowMoney();
  const pnl = fmt((c.ltp - c.avg_price) * c.quantity), target = heldTarget(row?.reading ?? null, c);
  const left = target && c.stop !== null ? rewardOf(target.price, c.ltp, c.stop) : null;
  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Open position call">
      <Head name={c.symbol} company={company} tag={<ActionTag a={c.action} />}
        signal={`You hold ${c.quantity}${c.entry_quantity !== c.quantity ? ` of ${c.entry_quantity}` : ""} ${c.quantity === 1 ? "share" : "shares"}`} />
      <div>
        <p className="text-[13px] font-medium text-fg">{c.headline}</p>
        <p className="mt-0.5 text-[12px] leading-snug text-fg-2">{c.detail}</p>
      </div>
      <dl className="flex flex-col gap-2 text-[13px]" aria-label="Prices">
        <Row k={c.adopted ? "Taken over at" : "Bought at"} v={fmt(c.avg_price)} />
        {c.adopted && c.kite_avg_price != null && <Row k="Kite average" v={fmt(c.kite_avg_price)} />}
        <Row k="Price now" v={fmt(c.ltp)} />
        <Row k="Profit now" v={`₹${showMoney ? pnl : mask(pnl)}`} note={c.open_r != null ? `${c.open_r >= 0 ? "+" : ""}${c.open_r.toFixed(2)}R` : undefined}
          tone={c.ltp >= c.avg_price ? "text-bull" : "text-bear"} />
        {c.stop != null && <Row k="Stop-loss" v={fmt(c.stop)} note={c.initial_stop != null && c.stop !== c.initial_stop ? `was ${fmt(c.initial_stop)}` : undefined} tone="text-bear" />}
        {c.average != null && (c.rule === "multibagger" || short) && <Row k={c.rule === "multibagger" ? "40-week average" : "50-day average"} v={fmt(c.average)} />}
        {c.t1 != null && <Row k="Target 1" v={fmt(c.t1)} note={c.t1_hit ? "hit" : "sell half"} tone="text-bull" />}
        {target && <Row k={c.t1 != null ? "Final target" : "Target"} v={fmt(target.price)} note={target.from} tone="text-bull" />}
        {left !== null && <Row k="Risk to reward from here" v={ratio(left)} strong />}
      </dl>
      {c.rule && <p className="-mt-1 text-[12px] leading-snug text-fg-2">{MANAGED[c.rule]}</p>}
      {children}
      {row && !short && <ChartAnalysis row={row} ltp={c.ltp} tested={c.rule === "breakout"} />}
    </section>
  );
}

// What has to happen before this is a buy, in one sentence; the checks it misses follow it.
function waitFor(row: ScanRow): string {
  const missing = new Set(row.checks.filter((c) => !c.ok).map((c) => c.key));
  if (missing.has("tradable")) return "Nothing for now: the rules can't buy this stock.";
  if (row.beat === null || !row.checks.length) return row.reason;
  return `A close above ₹${fmt(row.beat)} on ${LEAD_VOLUME}x volume, near the day's high${missing.has("nifty") ? ", once the Nifty 50 is back above its 50-day average" : ""}.`;
}

// `short`: it follows the stock's Multibagger part, which already has the phase and the chart analysis.
function EntryCall({ call, row, short }: { call: Call; row: ScanRow; short?: boolean }) {
  const { kite } = useDesk();
  const [showMoney] = useShowMoney();
  const rs = (v: number) => { const t = Math.round(v).toLocaleString("en-IN"); return `₹${showMoney ? t : mask(t)}`; };
  const o = call.order, buying = call.action === "buy" && o;
  const equity = kite?.account_value ?? 0, cash = kite?.funds?.cash;
  const missing = row.checks.filter((c) => !c.ok), passed = row.checks.filter((c) => c.ok);
  const risk = row.reading?.risk ?? null;
  const plan = o ? planOf(row.reading, o.close, `${fmt(o.close)} – ${fmt(o.highest)}`, row.ltp, () => o.stop, TRADE_EXTENSION, o.stop)
    : planOf(row.reading, row.beat, `Above ${fmt(row.beat ?? 0)}`, row.ltp, (p) => (risk === null ? null : p - risk), TRADE_EXTENSION);
  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Entry call">
      <Head name={row.symbol} tag={<Tag tone={TAG_TONE[call.action]}>{call.tag}</Tag>}
        signal={row.checks.length ? (
          <span className="flex items-center gap-2">
            {missing.length ? "Breakout signal: not qualified yet" : "Breakout signal: qualified"}
            <span className="ml-auto flex items-center gap-1"><Readiness score={row.score} /><span>of 7</span></span>
          </span>
        ) : "Breakout signal: not checked"} />

      {buying ? (
        <div>
          <p className="text-[18px] leading-tight font-semibold text-fg">
            Buy {o.amount != null ? <><span className="num">₹{Math.round(o.amount).toLocaleString("en-IN")}</span> worth</> : `at the open on ${dayOf(o.session)}`}
          </p>
          {o.shares != null && <p className="mt-1 text-[14px] leading-snug font-medium text-fg">{count(o.shares)} at the open on {dayOf(o.session)}</p>}
          {o.state === "login" && <p className="mt-1 text-[13px] leading-snug text-fg">Log in to Kite to see how much to buy.</p>}
          <p className="mt-1.5 text-[13px] leading-snug text-fg-2">{call.say}</p>
        </div>
      ) : (
        <div>
          <h3 className="text-[13px] font-semibold text-fg">{o ? "Why not" : row.checks.length ? "Waiting for" : "No call"}</h3>
          <p className="mt-0.5 text-[13px] leading-snug text-fg">{o ? call.say : waitFor(row)}</p>
          {!o && missing.length > 0 && <div className="mt-1.5"><CheckList items={missing} /></div>}
        </div>
      )}

      {plan && <PlanRows plan={plan} ltp={row.ltp} extra={buying && o.risk != null && (
        <Row k="Loss at the stop" v={rs(o.risk)} note={equity > 0 ? `${((o.risk * 100) / equity).toFixed(2)}% of account` : undefined} tone="text-bear" />
      )} />}

      {!short && <ChartAnalysis row={row} ltp={row.ltp} tested={row.checks.length > 0} />}

      {(passed.length > 0 || buying) && (
        <div className="flex flex-col gap-2 border-t border-hairline pt-3">
          {passed.length > 0 && <More title={`${passed.length} of 7 checks passed`}><CheckList items={passed} /></More>}
          {buying && o.shares != null && o.risk_money != null && (
            <More title="How the shares are worked out">
              <div className="text-[12px] leading-relaxed text-fg-2">
                {equity > 0 && <div className="num">{rs(equity)} × {o.risk_pct}% = {rs(o.risk_money)} risk</div>}
                <div className="num">{rs(o.risk_money)} ÷ ₹{fmt(o.price - o.stop)} a share = {count(Math.floor(o.risk_money / (o.price - o.stop)))}</div>
                {o.cut && <div>Cut to {count(o.shares)} by {o.cut}</div>}
                {cash != null && <div>You have <span className="num">{rs(cash)}</span> free on Kite.</div>}
              </div>
            </More>
          )}
        </div>
      )}
    </section>
  );
}
