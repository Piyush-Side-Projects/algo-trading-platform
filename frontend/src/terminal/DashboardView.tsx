// Dashboard: what the whole market is doing (backend app/market/overview.py), from the last evening's closes. Index moves,
// sectors, breadth and India VIX. Nothing about single stocks or the account: those have their own tabs.
import { useEffect, useMemo, useRef, useState } from "react";
import { ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, createChart, type Time } from "lightweight-charts";
import DataTable, { columnHelper } from "@/components/DataTable";
import { chartColors } from "@/components/chartTheme";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { SutraLoader } from "../brand/SutraMark";
import { useTheme } from "../theme";
import type { MarketIndex, MarketOverview } from "../types";
import { Empty, Panel } from "./ReportView";

type Values = (number | null)[];
const PERIODS: [number, string][] = [[21, "1 month"], [63, "3 months"], [126, "6 months"], [250, "1 year"]]; // in sessions
// The indexes drawn as lines; the table has all of them. An index keeps its colour in every period.
const DRAWN: [string, string][] = [["nifty50", "--accent-cta"], ["midcap150", "--series-2"], ["smallcap250", "--series-3"], ["bank", "--series-7"]];

const sign = (n: number) => (n > 0 ? "+" : n < 0 ? "−" : "");
const pct = (n: number | null | undefined, digits = 1) => (n == null ? "–" : `${sign(Number(n.toFixed(digits)))}${Math.abs(n).toFixed(digits)}%`);
const share = (n: number | null | undefined) => (n == null ? "–" : `${n.toFixed(0)}%`);
const toneOf = (n: number | null | undefined) => (n == null || n === 0 ? undefined : n > 0 ? "text-bull" : "text-bear");
const day = (s: string) => new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
const lastOf = (v: Values) => v.filter((x) => x != null).at(-1) ?? null;

/** % change over the last `n` sessions; null when either close is missing. */
function change(closes: Values, n: number) {
  const now = closes.at(-1), then = closes.at(-1 - n);
  return now == null || then == null ? null : (now / then - 1) * 100;
}

let keptPeriod = 126;

export default function DashboardView() {
  const [m, setM] = useState<MarketOverview | null>(null);
  const [error, setError] = useState("");
  const [period, setPeriod] = useState(keptPeriod);
  const load = () => { setError(""); api.market().then(setM).catch((e) => setError(e instanceof Error ? e.message : String(e))); };
  useEffect(load, []);
  if (error) return (
    <div role="alert" className="flex flex-wrap items-center gap-3 p-4 text-[13px] text-bear">
      Couldn't load the market overview. {error}
      <button type="button" onClick={load} className="text-cta">Try again</button>
    </div>
  );
  if (!m) return <div className="grid h-full place-items-center"><SutraLoader label="Loading the market overview" /></div>;
  if (!m.as_of || !m.breadth) return <Empty h={320}>The market overview shows here after the next evening scan, on weekdays at 6:30 PM.</Empty>;
  return <Overview m={m} b={m.breadth} period={period} onPeriod={(n) => { keptPeriod = n; setPeriod(n); }} />;
}

function Overview({ m, b, period, onPeriod }: { m: MarketOverview; b: NonNullable<MarketOverview["breadth"]>; period: number; onPeriod: (n: number) => void }) {
  // One close more than the moves: the first is what the period is measured from.
  const cut = <T,>(v: T[]) => v.slice(-period - 1);
  const days = useMemo(() => m.days.slice(-period - 1), [m, period]);
  const main = m.indexes.filter((x) => x.group === "main"), sectors = m.indexes.filter((x) => x.group === "sector");
  const moves = useMemo(() => DRAWN.flatMap(([key, colour]): Series[] => {
    const x = m.indexes.find((i) => i.key === key);
    const closes = x?.closes.slice(-period - 1) ?? [], first = closes.find((c) => c != null);
    return x && first != null ? [{ label: x.label.replace("Nifty Midcap", "Midcap").replace("Nifty Smallcap", "Smallcap"), colour, values: closes.map((c) => (c == null ? null : (c / first - 1) * 100)) }] : [];
  }), [m, period]);
  const above = useMemo((): Series[] => [{ label: "50-day average", colour: "--accent-cta", values: cut(b.above50) }, { label: "200-day average", colour: "--series-2", values: cut(b.above200) }], [b, period]); // eslint-disable-line react-hooks/exhaustive-deps
  const vix = useMemo((): Series[] => [{ label: "India VIX", colour: "--accent-cta", values: cut(m.vix) }], [m, period]); // eslint-disable-line react-hooks/exhaustive-deps
  const rose = useMemo((): Series[] => [{ label: "Rose", colour: "--bull-mark", bars: true, values: cut(b.up) }, { label: "Fell", colour: "--bear-mark", bars: true, below: true, values: cut(b.down) }], [b, period]); // eslint-disable-line react-hooks/exhaustive-deps
  const year = useMemo((): Series[] => [{ label: "1-year highs", colour: "--bull-mark", bars: true, values: cut(b.highs) }, { label: "1-year lows", colour: "--bear-mark", bars: true, below: true, values: cut(b.lows) }], [b, period]); // eslint-disable-line react-hooks/exhaustive-deps
  const name = PERIODS.find(([n]) => n === period)![1];

  return (
    <div className="h-full overflow-auto p-4">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h2 className="text-[16px] font-semibold text-fg">{m.state ? STATE[m.state.kind] : "Market overview"}</h2>
          <p className="mt-0.5 text-[13px] leading-relaxed text-fg-2">
            {m.state && <>Nifty 50 is {m.state.nifty_above_50 ? "above" : "under"} its 50-day average, and {Math.floor(m.state.above200)}% of {m.stocks} stocks are above their 200-day average. </>}
            Closing prices of <span className="num">{day(m.as_of!)}</span>.
          </p>
        </div>
        <div role="radiogroup" aria-label="Period" className="flex h-8 shrink-0 rounded-sm border border-hairline-strong bg-panel">
          {PERIODS.map(([n, l], i) => (
            <button key={n} type="button" role="radio" aria-checked={period === n} onClick={() => onPeriod(n)}
              className={cn("whitespace-nowrap px-3 text-[13px] text-fg-2 transition-colors hover:text-fg", i > 0 && "border-l border-hairline", period === n && "bg-cta-tint font-medium text-fg")}>{l}</button>
          ))}
        </div>
      </div>

      <div className="grid gap-4 min-[1100px]:grid-cols-6">
        <Cell wide><Panel title="Indexes">
          {moves.length ? <Chart days={days} series={moves} format={(v) => pct(v)} axis={(v) => pct(v, 0)} zero label={`Change of the main indexes over ${name}`} h={268} /> : <Empty h={300}>Index prices are missing. They are asked for again this evening.</Empty>}
        </Panel></Cell>
        <Cell narrow><Panel title={`Sectors, ${name}`}><Sectors rows={sectors} period={period} /></Panel></Cell>
        <Cell><Panel title="Stocks above their average">
          <Chart days={days} series={above} format={share} axis={share} guide={50} range={[0, 100]} label="Share of stocks above their 50-day and 200-day average" />
        </Panel></Cell>
        <Cell><Panel title="Volatility">
          {lastOf(m.vix) == null ? <Empty h={236}>India VIX is missing. It is asked for again this evening.</Empty>
            : <Chart days={days} series={vix} format={(v) => (v == null ? "–" : v.toFixed(1))} axis={(v) => v.toFixed(1)} label="India VIX" note={vixNote(m.vix)} />}
        </Panel></Cell>
        <Cell><Panel title="Stocks that rose and fell each day">
          <Chart days={days} series={rose} format={(v) => String(v ?? "–")} axis={(v) => String(Math.abs(Math.round(v)))} label="Stocks that rose and fell each day" />
        </Panel></Cell>
        <Cell><Panel title="New highs and lows">
          <Chart days={days} series={year} format={(v) => String(v ?? "–")} axis={(v) => String(Math.abs(Math.round(v)))} label="Stocks closing at a 1-year high or low" />
        </Panel></Cell>
      </div>

      {main.length > 0 && <div className="mt-4"><Panel title="Index moves">
        <DataTable className="min-w-[680px]" data={main} columns={columns} rowKey={(x) => x.key} />
      </Panel></div>}
    </div>
  );
}

const STATE = { strong: "Strong market", choppy: "Mixed market", weak: "Weak market" } as const;

/** Where India VIX stands in its own year. */
function vixNote(vix: Values) {
  const all = vix.filter((x) => x != null), now = lastOf(vix);
  if (now == null || all.length < 60) return undefined;
  const under = Math.round((all.filter((x) => x < now).length / all.length) * 100);
  return under >= 50 ? `Higher than on ${under}% of days this year` : `Lower than on ${Math.round((all.filter((x) => x > now).length / all.length) * 100)}% of days this year`;
}

const Cell = ({ wide, narrow, children }: { wide?: boolean; narrow?: boolean; children: React.ReactNode }) =>
  <div className={cn("grid min-w-0", wide ? "min-[1100px]:col-span-4" : narrow ? "min-[1100px]:col-span-2" : "min-[1100px]:col-span-3")}>{children}</div>;

/** `below`: bars drawn under zero, for the count that is the opposite of the one above. */
interface Series { label: string; colour: string; values: Values; bars?: boolean; below?: boolean }

function Chart({ days, series, format, axis, label, note, zero, guide, range, h = 200 }: {
  days: string[]; series: Series[]; format: (v: number | null) => string; axis: (v: number) => string; label: string; note?: string;
  zero?: boolean; guide?: number; range?: [number, number]; h?: number;
}) {
  const [theme] = useTheme();
  const box = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    const k = chartColors(), css = getComputedStyle(document.documentElement);
    const c = createChart(box.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: k.muted, fontFamily: k.font, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: k.grid } },
      rightPriceScale: { borderColor: k.border, ...(range && { scaleMargins: { top: 0.04, bottom: 0.04 } }) }, timeScale: { borderColor: k.border },
      crosshair: { mode: CrosshairMode.Magnet }, handleScroll: false, handleScale: false,
      localization: { priceFormatter: axis },
    });
    const drawn = series.map((s) => {
      const color = css.getPropertyValue(s.colour).trim(), base = { color, priceLineVisible: false, lastValueVisible: false };
      const line = s.bars ? c.addSeries(HistogramSeries, base)
        : c.addSeries(LineSeries, { ...base, lineWidth: 2, crosshairMarkerRadius: 4, ...(range && { autoscaleInfoProvider: () => ({ priceRange: { minValue: range[0], maxValue: range[1] } }) }) });
      line.setData(days.map((d, i) => { const v = s.values[i]; return v == null ? { time: d as Time } : { time: d as Time, value: s.below ? -v : v }; }));
      return line;
    });
    const level = zero ? 0 : guide;
    if (level != null) drawn[0]?.createPriceLine({ price: level, color: k.muted, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
    c.timeScale().fitContent();
    const by = new Map(days.map((d, i) => [d, i]));
    c.subscribeCrosshairMove((e) => setAt(e.time ? by.get(String(e.time)) ?? null : null));
    return () => c.remove();
  }, [days, series, theme]); // eslint-disable-line react-hooks/exhaustive-deps
  const i = at != null && at < days.length ? at : days.length - 1;
  return (
    <div className="p-3">
      <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px]">
        {series.map((s) => (
          <span key={s.label} className="flex items-center gap-1.5">
            <span aria-hidden className={s.bars ? "size-2 rounded-[1px]" : "h-0.5 w-3 rounded-full"} style={{ background: `var(${s.colour})` }} />
            <span className="text-fg-2">{s.label}</span>
            <span className="num text-fg">{format(s.values[i] ?? null)}</span>
          </span>
        ))}
        {note && <span className="text-fg-2">{note}</span>}
        <span className="num ml-auto text-[11px] text-fg-3">{day(days[i])}</span>
      </div>
      <div ref={box} style={{ height: h }} role="img" aria-label={`${label}. Latest: ${series.map((s) => `${s.label} ${format(s.values.at(-1) ?? null)}`).join(", ")}`} />
    </div>
  );
}

// Best first. Falls run left of the centre line, rises right.
function Sectors({ rows, period }: { rows: MarketIndex[]; period: number }) {
  const moves = rows.map((x) => ({ ...x, v: change(x.closes, period) })).filter((x): x is MarketIndex & { v: number } => x.v != null).sort((a, b) => b.v - a.v);
  if (!moves.length) return <Empty h={300}>Sector prices are missing. They are asked for again this evening.</Empty>;
  const max = Math.max(1, ...moves.map((x) => Math.abs(x.v)));
  return (
    <ul className="flex flex-col justify-between px-3 py-2 text-[12px] min-[1100px]:h-[312px]">
      {moves.map((x) => (
        <li key={x.key} className="grid grid-cols-[116px_minmax(0,1fr)_52px] items-center gap-2 py-0.5 leading-4">
          <span className="text-fg">{x.label}</span>
          <span aria-hidden className="relative h-1.5">
            <span className="absolute inset-y-[-4px] left-1/2 w-px bg-hairline-strong" />
            <span className={cn("absolute inset-y-0", x.v >= 0 ? "left-1/2 rounded-r-full bg-bull-mark" : "right-1/2 rounded-l-full bg-bear-mark")} style={{ width: `${(Math.abs(x.v) / max) * 50}%` }} />
          </span>
          <span className={cn("num text-right", toneOf(x.v))}>{pct(x.v)}</span>
        </li>
      ))}
    </ul>
  );
}

const cc = columnHelper<MarketIndex>();
const moved = (id: string, header: string, n: number) =>
  cc.accessor((x) => change(x.closes, n) ?? undefined, { id, header, sortUndefined: "last", meta: { numeric: true }, cell: (c) => { const v = c.getValue(); return <span className={toneOf(v)}>{pct(v)}</span>; } });
const columns = [
  cc.accessor("label", { header: "Index", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
  cc.accessor((x) => x.closes.at(-1) ?? undefined, { id: "close", header: "Close", sortUndefined: "last", meta: { numeric: true }, cell: (c) => c.getValue()?.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) ?? "–" }),
  moved("d1", "1 day", 1), moved("w1", "1 week", 5), moved("m1", "1 month", 21), moved("m3", "3 months", 63), moved("m6", "6 months", 126), moved("y1", "1 year", 250),
  cc.accessor((x) => { const now = x.closes.at(-1); return now == null ? undefined : (now / Math.max(...x.closes.filter((c) => c != null)) - 1) * 100; },
    { id: "high", header: "From 1-year high", sortUndefined: "last", meta: { numeric: true }, cell: (c) => pct(c.getValue()) }),
];
