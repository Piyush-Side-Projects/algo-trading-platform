// The pieces every call panel is built from (PickPanel, MultibaggerPanel, a held stock), so that each reads the same way, top to
// bottom: name and price, what to do, buy zone to risk and reward, timing, phase, why this stock, then the checklist. Values, not sentences.
import type { ReactNode } from "react";
import { Check, ChevronRight, CircleDashed, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PhaseRead, PhaseResult } from "../types";
import { PhaseMark } from "./bits";
import { price as fmt } from "./call";
import { fibAt, placeIn, timingOf, type Plan, type Tone, type YearRange } from "./plan";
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

// Buy zone, stop-loss, target, and the reward for each rupee at risk: at the planned price, and at the price now when that is another one.
export function PlanRows({ plan, lead, extra }: { plan: Plan; lead?: ReactNode; extra?: ReactNode }) {
  const t = plan.target, tone = (r: number | null) => (r !== null && r < 1 ? "text-bear" : undefined);
  return (
    <dl className="flex flex-col gap-2 text-[13px]" aria-label="Prices">
      {lead}
      {plan.zone && <Row k="Buy zone" v={`${fmt(plan.zone[0])} – ${fmt(plan.zone[1])}`} strong title="From the 50-day average to 5% over it" />}
      <Row k="Stop-loss" v={fmt(plan.stop)} note={away(plan.stop, plan.buy)} tone="text-bear" />
      <Row k="Target" v={t ? fmt(t.price) : plan.reading ? "…" : "None"} note={t ? `${t.from === "sell order" ? "" : "guide, "}${away(t.price, plan.buy)}` : undefined} tone={t ? "text-bull" : undefined}
        title={t ? (t.from === "sell order" ? "Place it as a sell order on Kite" : `${t.from}. A guide: a rising stock is held past it until an exit rule sells it`) : undefined} />
      <Row k="Risk to reward" v={plan.reading ? "…" : ratio(plan.planned)} tone={tone(plan.planned)} strong title={`Bought at ${fmt(plan.buy)}: what the target pays for each rupee lost at the stop-loss`} />
      {plan.now && <Row k="If you buy now" v={ratio(plan.now.reward)} tone={tone(plan.now.reward)} note={`stop ${fmt(plan.now.stop)}`} />}
      {extra}
    </dl>
  );
}

const TONE: Record<Tone, string> = { good: "text-bull", warn: "text-warn", bad: "text-bear", plain: "text-fg" };
const Words = ({ children }: { children: ReactNode }) => <span className="font-sans font-medium">{children}</span>;

/** When to buy and when not to, for a stock the live setup gives no call on. */
export function TimingSection({ row, ltp }: { row: ScanRow; ltp: number }) {
  const t = timingOf(row, ltp), r = row.reading;
  if (!t || !r) return null;
  const v = t.verdict, theme = row.themeTrend;
  return (
    <Section title="Timing">
      <p className={cn("mb-2 text-[13px] leading-snug font-medium", TONE[v.tone])}>{v.say}</p>
      <dl className="flex flex-col gap-2 text-[13px]">
        <Row k="Price" v={<Words>{t.price.say}</Words>} tone={TONE[t.price.tone]} title={`50-day average ${fmt(r.average!)}`} />
        {t.heat && <Row k="RSI" note={`${r.rsiDay!.toFixed(0)} day${r.rsiWeek !== null ? `, ${r.rsiWeek.toFixed(0)} week` : ""}`} v={<Words>{t.heat.say}</Words>} tone={TONE[t.heat.tone]} title="From 70 on either timeframe it is overbought" />}
        {t.value && row.pick && <Row k="Value" note={`P/E ${row.pick.pe.toFixed(0)}${theme ? `, theme ${theme.pe.toFixed(0)}` : ""}`} v={<Words>{t.value.say}</Words>} tone={TONE[t.value.tone]}
          title="P/E against yearly profit growth: over 2 times the growth is overvalued, under 1 is cheap" />}
      </dl>
      <RangeBar y={r.range} ltp={ltp} />
    </Section>
  );
}

/** The same readings for a stock with a call: closed and without colours, because none of them decides it. */
export function Background({ row, ltp }: { row: ScanRow; ltp: number }) {
  const t = timingOf(row, ltp), r = row.reading, ph = row.phaseDetail;
  if (!t || !r) return null;
  return (
    <div className="border-t border-hairline pt-3">
      <More title="Background, not part of the call">
        <dl className="flex flex-col gap-2 text-[13px]">
          {t.heat && <Row k="RSI" v={<Words>{t.heat.say}</Words>} note={`${r.rsiDay!.toFixed(0)} day${r.rsiWeek !== null ? `, ${r.rsiWeek.toFixed(0)} week` : ""}`} />}
          {t.value && row.pick && <Row k="Value" v={<Words>{t.value.say}</Words>} note={`P/E ${row.pick.pe.toFixed(0)}`} />}
          {ph && <><PhaseRow k="Weekly phase" p={ph.higher} /><PhaseRow k="Daily phase" p={ph.current} /></>}
        </dl>
        <RangeBar y={r.range} ltp={ltp} />
      </More>
    </div>
  );
}

// Premium or discount: where the price stands between the 1-year low and high. The middle (Fibonacci 50%) is the fair price.
function RangeBar({ y, ltp }: { y: YearRange; ltp: number }) {
  const at = placeIn(y, ltp), fair = fibAt(y, 50), premium = ltp > fair;
  return (
    <div className="mt-3">
      <dl className="text-[13px]"><Row k="1-year range" v={<Words>{premium ? "Premium" : "Discount"}</Words>} tone={premium ? "text-warn" : "text-bull"} /></dl>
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
  <Row k={k} v={p ? <span className="font-sans"><PhaseMark phase={p.phase} early={p.confidence === "early"} /></span> : <span className="font-sans text-fg-3">Not known yet</span>} title={p?.reason} />
);
const PUSH = { buyers: { t: "Buyers", tone: "text-bull" }, sellers: { t: "Sellers", tone: "text-bear" }, none: { t: "Neither side", tone: "text-fg" } } as const;

export function PhaseSection({ ph }: { ph: PhaseResult | null }) {
  if (!ph) return null;
  return (
    <Section title="Phase">
      <dl className="flex flex-col gap-2 text-[13px]">
        <PhaseRow k="Weekly" p={ph.higher} />
        <PhaseRow k="Daily" p={ph.current} />
        {ph.aggression && <Row k="Pushing now" v={<Words>{PUSH[ph.aggression.side].t}</Words>} tone={PUSH[ph.aggression.side].tone} title={ph.aggression.reason} />}
      </dl>
    </Section>
  );
}

const signed = (x: number) => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(0)}%`;

/** Why this stock: its profit, its strength, the trend of its theme. */
export function WhySection({ row, ltp }: { row: ScanRow; ltp: number }) {
  const p = row.pick, t = row.themeTrend, news = p?.news;
  if (!p && !row.theme) return null;
  const under = p && ltp > 0 ? Math.max(0, 1 - ltp / p.high) : null;
  const trend = !t || t.six === null ? null : t.six < 0 ? { say: "Falling", tone: "text-bear" } : t.growing / t.companies >= 0.6 ? { say: "Rising", tone: "text-bull" } : { say: "Mixed", tone: "text-fg" };
  return (
    <Section title="Why this stock">
      <dl className="flex flex-col gap-2 text-[13px]">
        {p && <Row k="Profit growth" v={<>{signed(p.year)}<span className="ml-1 font-sans">a year</span></>} note={`${signed(p.half)} in 6 months`} tone="text-bull" title="Profit of the last four quarters against a year ago and 6 months ago" />}
        {p && <Row k="Strength" v={<Words>{p.strong ? "Strong" : "Not strong yet"}</Words>} tone={p.strong ? "text-bull" : "text-warn"} note={p.six != null ? `price ${signed(p.six)} in 6 months` : "listed under 6 months ago"}
          title={under !== null ? `${(under * 100).toFixed(0)}% under its 1-year high` : undefined} />}
        {row.theme && <Row k="Theme" v={<Words>{row.theme}</Words>} />}
        {row.theme && <Row k="Theme trend" v={trend ? <Words>{trend.say}</Words> : <span className="font-sans text-fg-3">Not known yet</span>} tone={trend?.tone}
          note={t ? `${t.growing} of ${t.companies} growing${t.six !== null ? `, price ${signed(t.six)}` : ""}` : undefined} title={t ? "Companies with yearly profit up over 25%, and the middle price change in 6 months" : undefined} />}
        {news && <Row k="News" v={<span className="font-sans">{news.text}</span>} title="Information only: news decides nothing" />}
      </dl>
    </Section>
  );
}
