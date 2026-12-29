// The pieces every call panel is built from (PickPanel, MultibaggerPanel, a held stock), so that each reads the same way, top to
// bottom (a Universe stock without the prices): name and price, what to do, the prices, where it stands (zone and stage), why this stock, then the checklist. Values, not sentences.
import type { ReactNode } from "react";
import type { SpeedSign } from "../api";
import { Check, ChevronRight, CircleDashed, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PhaseRead, PhaseResult } from "../types";
import { PhaseMark } from "./bits";
import { dayOf, price as fmt } from "./call";
import { fibAt, placeIn, readsOf, zoneOf, type Plan, type YearRange } from "./plan";
import type { ScanRow } from "./scanner";

const ICON = { size: 14, strokeWidth: 1.5 } as const;

export function StatusIcon({ s }: { s: "ok" | "fail" | "na" }) {
  if (s === "ok") return <Check {...ICON} className="mt-0.5 shrink-0 text-bull" aria-label="passed" />;
  if (s === "fail") return <X {...ICON} className="mt-0.5 shrink-0 text-bear" aria-label="missing" />;
  return <CircleDashed {...ICON} className="mt-0.5 shrink-0 text-fg-3" aria-label="not known" />;
}

export function Row({ k, v, note, tone, strong, title }: { k: string; v: ReactNode; note?: string; tone?: string; strong?: boolean; title?: string }) {
  return (
    <div className="flex items-baseline gap-2" title={title}>
      <dt className="shrink-0 text-fg-2">{k}</dt>
      <dd className="ml-auto flex flex-wrap items-baseline justify-end gap-x-2 text-right">
        {note && <span className="text-[11px] text-fg-3">{note}</span>}
        <span className={cn("num text-fg", strong && "font-semibold", tone)}>{v}</span>
      </dd>
    </div>
  );
}

export function Head({ name, company, tag, ltp, changePct }: { name: string; company?: string | null; tag: ReactNode; ltp?: number; changePct?: number }) {
  return (
    <header>
      <div className="flex items-center justify-between gap-2">
        <h2 className="truncate text-[16px] font-semibold text-fg">{name}</h2>
        <span className="shrink-0">{tag}</span>
      </div>
      {company && <p className="mt-0.5 truncate text-[12px] text-fg-2" title={company}>{company}</p>}
      {ltp != null && ltp > 0 && (
        <p className="num mt-1.5 flex items-baseline gap-2">
          <span className="text-[18px] leading-tight font-semibold text-fg">{fmt(ltp)}</span>
          {changePct !== undefined && <span className={cn("text-[12px]", changePct >= 0 ? "text-bull" : "text-bear")} title="Change today">{changePct >= 0 ? "+" : "−"}{Math.abs(changePct).toFixed(1)}%</span>}
        </p>
      )}
    </header>
  );
}

export const Tag = ({ tone, children }: { tone: string; children: string }) => (
  <span className={cn("inline-flex h-6 items-center rounded-sm border px-2 text-[12px] font-medium", tone)}>{children}</span>
);

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-hairline pt-3">
      <h3 className="mb-2 text-[13px] font-semibold text-fg">{title}</h3>
      {children}
    </section>
  );
}

export function More({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-1 text-[12px] text-fg-2 hover:text-fg">
        <ChevronRight size={12} strokeWidth={1.5} className="transition-transform group-open:rotate-90" />{title}
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  );
}

export function CheckList({ items }: { items: { key: string; ok?: boolean | null; text: string }[] }) {
  return (
    <ul>
      {items.map((c) => (
        <li key={c.key} className="flex gap-2 py-1">
          <StatusIcon s={c.ok == null ? "na" : c.ok ? "ok" : "fail"} />
          <span className={cn("text-[13px] leading-snug", c.ok == null ? "text-fg-2" : "text-fg")}>{c.text}</span>
        </li>
      ))}
    </ul>
  );
}

const away = (p: number, from: number) => { const v = ((p - from) / from) * 100; return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)}%`; };
export const ratio = (r: number | null) => (r === null ? "–" : `1 : ${r.toFixed(1)}`);

const BUY = { open: "Buy at the open, up to", limit: "Buy at", above: "Buy above" } as const;
const WHY = { open: "At most 5% over the last close", limit: "The last close less one average day's move, because it ran fast", above: "The price it has to be back over: up 20% in 6 months and within 10% of its 1-year high" } as const;

/** Radar: why the stock is here, and exactly what it waits for. */
export function WaitSection({ why, items }: { why: string; items: string[] }) {
  return (
    <div className="flex flex-col gap-2">
      <p className="text-[13px] leading-snug text-fg"><span className="text-fg-2">On the Radar because </span>{why}</p>
      <h3 className="text-[13px] font-semibold text-fg">Waiting for</h3>
      <ul className="flex flex-col gap-1.5">
        {items.map((t) => <li key={t} className="flex gap-2 text-[13px] leading-snug text-fg"><CircleDashed {...ICON} className="mt-0.5 shrink-0 text-warn" aria-hidden />{t}</li>)}
      </ul>
    </div>
  );
}

/** The same rows for every stock of Opportunity and Radar: buy, stop-loss, target, risk to reward, loss at the stop. `plan` null = still being read. */
export function PlanRows({ plan, close, until, risk, free }: { plan: Plan | null; close?: number; until?: string | null; risk?: ReactNode; free?: ReactNode }) {
  const t = plan?.target, tone = (r: number | null) => (r !== null && r < 1 ? "text-bear" : undefined), wait = "…";
  return (
    <dl className="flex flex-col gap-2 text-[13px]" aria-label="Prices">
      <Row k={plan ? BUY[plan.way] : "Buy at"} v={plan ? fmt(plan.limit) : wait} note={plan && plan.way !== "open" && close ? `${fmt(close)} now` : undefined} strong title={plan ? WHY[plan.way] : undefined} />
      {until && <Row k="Valid until" v={dayOf(until)} />}
      <Row k="Stop-loss" v={plan ? fmt(plan.stop) : wait} note={plan ? away(plan.stop, plan.buy) : undefined} tone={plan ? "text-bear" : undefined} />
      <Row k="Target" v={t ? fmt(t.price) : !plan || plan.reading ? wait : "None"} note={t ? `${t.from === "sell order" ? "" : "guide, "}${away(t.price, plan!.buy)}` : undefined} tone={t ? "text-bull" : undefined}
        title={t ? (t.from === "sell order" ? "Place it as a sell order on Kite" : `${t.from}. A guide: a rising stock is held past it until an exit rule sells it`) : undefined} />
      <Row k="Risk to reward" v={!plan || plan.reading ? wait : ratio(plan.planned)} tone={plan ? tone(plan.planned) : undefined} strong title={plan ? `Bought at ${fmt(plan.buy)}: what the target pays for each rupee lost at the stop-loss` : undefined} />
      {risk ?? <Row k="Loss at the stop" v={plan ? `₹${fmt(plan.buy - plan.stop)}` : wait} note="per share" tone={plan ? "text-bear" : undefined} />}
      {free}
    </dl>
  );
}

/** Why the buy price is what it is: buy now, or ask less first. */
export function Speed({ signs, way }: { signs: SpeedSign[]; way?: Plan["way"] }) {
  if (!signs.length) return null;
  const on = signs.filter((s) => s.on).length;
  return (
    <More title={`${on >= 3 ? "Ran fast" : "Calm"}: ${on} of 6 signs${way === "limit" ? ", so ask less first" : ""}`}>
      <ul className="flex flex-col gap-1.5 text-[12px]">
        {signs.map((s) => (
          <li key={s.key} className="flex items-baseline justify-between gap-3">
            <span className={cn("text-fg", s.on && "font-medium")}>{s.text}</span>
            <span className={cn("shrink-0", s.on ? "text-warn" : "text-fg-3")}>{s.on ? "Yes" : "No"}, {s.limit}</span>
          </li>
        ))}
      </ul>
    </More>
  );
}

const Words = ({ children }: { children: ReactNode }) => <span className="font-sans font-medium">{children}</span>;
const Unknown = ({ children = "Not known yet" }: { children?: string }) => <span className="font-sans text-fg-3">{children}</span>;

/** Which zone and which stage the stock is in, the same for every stock. No signal colours: none of it decides the call. */
export function WhereSection({ row, plan, ltp }: { row: ScanRow; plan?: Plan | null; ltp: number }) {
  const r = row.reading, ph = row.phaseDetail, at = r && ltp > 0 ? placeIn(r.range, ltp) : null;
  return (
    <Section title="Where it is now">
      <dl className="flex flex-col gap-2 text-[13px]">
        {plan !== undefined && <Row k="Zone" v={plan && ltp > 0 ? <Words>{zoneOf(plan, ltp)}</Words> : <Unknown />} title="The price now against the buy price above" />}
        <Row k="1-year range" v={at !== null ? <Words>{at > 50 ? "Premium" : "Discount"}</Words> : <Unknown />} note={at !== null ? `${at.toFixed(0)}% of the way up` : undefined} title="Premium is the upper half between its 1-year low and high. Strong stocks are nearly always there" />
        <Row k="Setup stage" v={row.total ? <>{row.score} of {row.total}</> : <Unknown>Not in the setup</Unknown>} note={row.total ? "checks passed" : undefined} />
        <PhaseRow k="Weekly phase" p={ph?.higher} />
        <PhaseRow k="Daily phase" p={ph?.current} />
      </dl>
    </Section>
  );
}

/** Readings that decide nothing: closed, without signal colours. */
export function Background({ row, ltp }: { row: ScanRow; ltp: number }) {
  const r = row.reading, { heat, value } = readsOf(row), push = row.phaseDetail?.aggression;
  if (!r) return null;
  return (
    <div className="border-t border-hairline pt-3">
      <More title="Background, not part of the call">
        <dl className="flex flex-col gap-2 text-[13px]">
          {heat && <Row k="RSI" v={<Words>{heat}</Words>} note={`${r.rsiDay!.toFixed(0)} day${r.rsiWeek !== null ? `, ${r.rsiWeek.toFixed(0)} week` : ""}`} />}
          {value && row.pick && <Row k="Value" v={<Words>{value}</Words>} note={`P/E ${row.pick.pe.toFixed(0)}`} />}
          {push && <Row k="Pushing now" v={<Words>{PUSH[push.side]}</Words>} title={push.reason} />}
        </dl>
        <RangeBar y={r.range} ltp={ltp} />
      </More>
    </div>
  );
}

// Premium or discount: where the price stands between the 1-year low and high. The middle (Fibonacci 50%) is the fair price.
function RangeBar({ y, ltp }: { y: YearRange; ltp: number }) {
  const at = placeIn(y, ltp), fair = fibAt(y, 50);
  return (
    <div className="mt-3">
      <div className="relative mt-2 flex h-2" role="img" aria-label={`${Math.round(at)}% of the way from the 1-year low to the 1-year high`}>
        <span className="flex-1 rounded-l-sm bg-bull-mark/25" /><span className="flex-1 rounded-r-sm bg-warn-mark/25" />
        <span className="absolute -inset-y-0.5 left-1/2 w-px bg-fg-3" />
        <span className="absolute -inset-y-1 w-[3px] -translate-x-1/2 rounded-[1px] bg-fg" style={{ left: `${at}%` }} />
      </div>
      <div className="mt-1.5 grid grid-cols-3 text-[11px] text-fg-2">
        <span>Low<span className="num block text-fg">{fmt(y.low)}</span></span>
        <span className="text-center">Fair<span className="num block text-fg">{fmt(fair)}</span></span>
        <span className="text-right">High<span className="num block text-fg">{fmt(y.high)}</span></span>
      </div>
    </div>
  );
}

const PhaseRow = ({ k, p }: { k: string; p: PhaseRead | null | undefined }) => (
  <Row k={k} v={p ? <span className="font-sans"><PhaseMark phase={p.phase} early={p.confidence === "early"} /></span> : <Unknown />} title={p?.reason} />
);
const PUSH = { buyers: "Buyers", sellers: "Sellers", none: "Neither side" } as const;

const signed = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(0)}%`;

/** Why this stock: its profit, its strength, the trend of its theme. The same rows for every stock; what no scan has read says so. */
export function WhySection({ row, ltp }: { row: ScanRow; ltp: number }) {
  const p = row.pick, t = row.themeTrend, news = p?.news, r = row.reading;
  const high = p?.high ?? r?.range.high, six = p ? p.six : r?.six ?? null, strong = p ? p.strong : !!r && six !== null && six > 0.2 && r.close >= 0.9 * r.range.high;
  const under = high && ltp > 0 ? Math.max(0, 1 - ltp / high) : null;
  const trend = !t || t.six === null ? null : t.six < 0 ? { say: "Falling", tone: "text-bear" } : t.growing / t.companies >= 0.6 ? { say: "Rising", tone: "text-bull" } : { say: "Mixed", tone: "text-fg" };
  return (
    <Section title="Why this stock">
      <dl className="flex flex-col gap-2 text-[13px]">
        <Row k="Profit growth" v={p ? <>{signed(p.year)}<span className="ml-1 font-sans">a year</span></> : <Unknown>Doesn't pass the numbers</Unknown>} note={p ? `${signed(p.half)} in 6 months` : undefined} tone={p ? "text-bull" : undefined} title="Profit of the last four quarters against a year ago and 6 months ago" />
        <Row k="Strength" v={p || r ? <Words>{strong ? "Strong" : "Not strong yet"}</Words> : <Unknown />} tone={!p && !r ? undefined : strong ? "text-bull" : "text-warn"} note={six !== null ? `price ${signed(six)} in 6 months` : p || r ? "listed under 6 months ago" : undefined}
          title={under !== null ? `${(under * 100).toFixed(0)}% under its 1-year high` : undefined} />
        <Row k="Theme" v={row.theme ? <Words>{row.theme}</Words> : <Unknown />} />
        <Row k="Theme trend" v={trend ? <Words>{trend.say}</Words> : <Unknown />} tone={trend?.tone}
          note={t ? `${t.growing} of ${t.companies} growing${t.six !== null ? `, price ${signed(t.six)}` : ""}` : undefined} title={t ? "Companies with yearly profit up over 25%, and the middle price change in 6 months" : undefined} />
        {news && <Row k="News" v={<span className="font-sans">{news.text}</span>} title="Information only: news decides nothing" />}
      </dl>
    </Section>
  );
}
