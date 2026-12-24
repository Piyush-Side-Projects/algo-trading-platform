// The pieces every call panel is built from (breakout, Multibagger, held), so that each stock reads the same way, top to bottom:
// name, signal and status, what it waits for, prices, reward to risk, phase, chart analysis.
import type { ReactNode } from "react";
import { Check, ChevronRight, CircleDashed, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PhaseRead } from "../types";
import { PhaseMark } from "./bits";
import { price as fmt } from "./call";
import { fibAt, placeIn, type Plan } from "./plan";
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

export function Head({ name, company, signal, tag }: { name: string; company?: string | null; signal: ReactNode; tag: ReactNode }) {
  return (
    <header>
      <div className="flex items-center justify-between gap-2">
        <h2 className="truncate text-[16px] font-semibold text-fg">{name}</h2>
        <span className="shrink-0">{tag}</span>
      </div>
      {company && <p className="mt-0.5 text-[12px] leading-snug text-fg-2">{company}</p>}
      <div className="mt-1 text-[12px] leading-snug text-fg-2">{signal}</div>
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

// Buy range, price, stop-loss, target, then the reward for each rupee at risk: at the planned price and now. `long`: a Multibagger stock.
export function PlanRows({ plan, ltp, long, extra }: { plan: Plan; ltp: number; long?: boolean; extra?: ReactNode }) {
  const t = plan.target, rewardTone = (r: number | null) => (r !== null && r < 1 && !long ? "text-bear" : undefined);
  return (<div>
    <dl className="flex flex-col gap-2 text-[13px]" aria-label="Prices">
      <Row k="Buy range" v={plan.range} strong />
      {ltp > 0 && <Row k="Price now" v={fmt(ltp)} />}
      <Row k="Stop-loss" v={fmt(plan.stop)} note={away(plan.stop, plan.buy)} tone="text-bear" />
      <Row k="Target" v={t ? fmt(t.price) : "None"} note={t ? `${t.from}, ${away(t.price, plan.buy)}` : undefined} tone={t ? "text-bull" : undefined} />
      <Row k="Risk to reward" v={ratio(plan.planned)} tone={rewardTone(plan.planned)} strong title="What the target pays for each rupee lost at the stop-loss" />
      {ltp > 0 && <Row k="If you buy now" v={t && ltp >= t.price ? "Target passed" : ratio(plan.now)} tone={rewardTone(plan.now)} strong
        note={plan.nowStop !== null && Math.abs(plan.nowStop - plan.stop) > 0.005 ? `stop ${fmt(plan.nowStop)}` : undefined} />}
      {extra}
    </dl>
    {t && <p className="mt-2 text-[12px] leading-snug text-fg-2">{long ? "The target is a first guide. A multibagger is held past it." : "The target is a guide: a rising stock is held past it."}</p>}
  </div>);
}

function PhaseRow({ k, p }: { k: string; p: PhaseRead | null | undefined }) {
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2"><dt className="text-fg-2">{k}</dt><dd>{p ? <PhaseMark phase={p.phase} early={p.confidence === "early"} /> : <span className="text-fg-3">Not known yet</span>}</dd></div>
      {p && <p className="mt-0.5 text-[12px] leading-snug text-fg-2">{p.reason}</p>}
    </div>
  );
}

const PUSH = { buyers: { t: "Buyers", tone: "text-bull" }, sellers: { t: "Sellers", tone: "text-bear" }, none: { t: "Neither side", tone: "text-fg" } } as const;

/** Phase on both timeframes, then the chart in four lines. `tested`: the stock is read by the breakout rules, whose test says what a premium means. */
export function ChartAnalysis({ row, ltp, tested }: { row: ScanRow; ltp: number; tested: boolean }) {
  const ph = row.phaseDetail, r = row.reading;
  if (!ph && !r) return null;
  const over = row.average !== null && ltp > 0 ? ((ltp - row.average) / row.average) * 100 : null;
  return (
    <>
      <Section title="Phase">
        <dl className="flex flex-col gap-2 text-[13px]">
          <PhaseRow k="Weekly" p={ph?.higher} />
          <PhaseRow k="Daily" p={ph?.current} />
        </dl>
      </Section>
      <Section title="Chart analysis">
        <div className="flex flex-col gap-3">
          {r && ltp > 0 && <PricePaid row={row} ltp={ltp} tested={tested} />}
          <dl className="flex flex-col gap-2 text-[13px]">
            {over !== null && <Row k="50-day average" v={fmt(row.average!)} note={`price ${Math.abs(over).toFixed(1)}% ${over >= 0 ? "above" : "under"}`} />}
            {r?.support != null && <Row k="Support" v={fmt(r.support)} note="earlier low" />}
            {ph?.aggression && <Row k="Pushing now" v={<span className="font-sans">{PUSH[ph.aggression.side].t}</span>} tone={PUSH[ph.aggression.side].tone} title={ph.aggression.reason} />}
          </dl>
        </div>
      </Section>
    </>
  );
}

// Premium or discount: where the price stands between the 1-year low and high. The middle (Fibonacci 50%) is the fair price.
function PricePaid({ row, ltp, tested }: { row: ScanRow; ltp: number; tested: boolean }) {
  const y = row.reading!.range, at = placeIn(y, ltp), fair = fibAt(y, 50), premium = ltp > fair;
  return (
    <div>
      <div className="flex items-baseline justify-between text-[13px]">
        <span className="text-fg-2">Price against its 1-year range</span>
        <span className={cn("font-medium", premium ? "text-warn" : "text-bull")}>{premium ? "Premium" : "Discount"}</span>
      </div>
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
      <p className="mt-1.5 text-[12px] leading-snug text-fg-2">
        {ltp > y.high * 0.999 ? "At its 1-year high" : `${((1 - ltp / y.high) * 100).toFixed(1)}% under its 1-year high`}.
        {tested && (premium ? " A premium is normal for a breakout: in the 2-year test, buys closer to the high did better." : " Cheaper is not better for a breakout: in the 2-year test, buys closer to the high did better.")}
      </p>
    </div>
  );
}
