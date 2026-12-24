// Report: portfolio value and P&L, CAGR / alpha / drawdown against the Nifty 50, the equity curve against the index
// (both rebased to 100), allocation by sector, the R curve and drawdown, the trade audit, recovery and loss-streak
// runway (backend app/report/edge.py), and the call scorecard. How each number is worked out: backend
// app/report/report.py. Amounts follow the hide-amounts switch.
import { useEffect, useRef, useState } from "react";
import { BaselineSeries, ColorType, CrosshairMode, LineSeries, createChart, type IChartApi, type Time } from "lightweight-charts";
import { CircleCheck, CircleDashed, CircleX } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import DataTable, { columnHelper } from "@/components/DataTable";
import { chartColors } from "@/components/chartTheme";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { mask, money, useShowMoney } from "../format";
import { useTheme } from "../theme";
import type { CallOutcome, CurvePoint, Edge, Report } from "../types";
import { useDesk } from "./desk";
import { BySetup, setupName } from "./setups";

const EMPTY_RS = "00,00,000.00";
const sign = (n: number) => (n > 0 ? "+" : n < 0 ? "−" : "");

function useRs() {
  const [show] = useShowMoney();
  return (n: number | null | undefined, signed = false) => {
    if (n == null) return `₹${EMPTY_RS}`;
    const t = money(Math.abs(n));
    return `${signed ? sign(n) : n < 0 ? "−" : ""}₹${show ? t : mask(t)}`;
  };
}

export default function ReportView() {
  const { calls } = useDesk();
  const [r, setR] = useState<Report | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api.report().then((x) => { setR(x); setError(""); }).catch((e) => setError(String(e.message ?? e))); }, [calls]);
  const rs = useRs();
  const m = r?.metrics;
  const pctv = (n: number | null | undefined, signed = true) => (n == null ? null : `${signed ? sign(n) : ""}${Math.abs(n).toFixed(2)}%`);

  return (
    <div className="h-full overflow-auto p-4">
      <header className="mb-4 flex items-baseline justify-between gap-4">
        <h2 className="text-[14px] font-semibold">Report</h2>
        {m && m.days > 0 && <span className="num text-[11px] text-fg-3">{m.days} days</span>}
      </header>
      {error && <p className="mb-3 text-[12px] text-bear">{error}</p>}

      <section aria-label="Summary" className="mb-4 grid grid-cols-2 rounded-sm border border-hairline bg-panel min-[700px]:grid-cols-3 min-[1600px]:grid-cols-6">
        <Metric label="Portfolio value" value={m ? rs(m.portfolio_value) : `₹${EMPTY_RS}`}
          info={m?.source === "kite" ? "Kite cash plus shares at their last price." : "Read from Kite. Log in to Kite to see it."} />
        <Metric label="Unrealised P&L" value={m?.unrealised_pnl != null ? rs(m.unrealised_pnl, true) : `₹${EMPTY_RS}`} tone={m?.unrealised_pnl}
          info="Open positions at the last price minus what was paid for them." />
        <Metric label="Realised P&L" value={m?.realised_pnl != null ? rs(m.realised_pnl, true) : `₹${EMPTY_RS}`} tone={m?.realised_pnl}
          info="Sell price minus buy price, times shares, for every exit booked from Kite." />
        <Metric label="CAGR" value={pctv(m?.cagr_pct)} tone={m?.cagr_pct}
          info="Yearly growth rate of the equity curve. Shown after 30 days of history." />
        <Metric label="Alpha vs Nifty" value={pctv(m?.alpha_pct)} tone={m?.alpha_pct}
          info={m?.nifty_return_pct != null && m.portfolio_return_pct != null
            ? `Portfolio ${pctv(m.portfolio_return_pct)} minus Nifty 50 ${pctv(m.nifty_return_pct)} over the same days.`
            : "Portfolio return minus Nifty 50 return over the same days."} />
        <Metric label="Max drawdown" value={m?.max_drawdown_pct != null ? `${m.max_drawdown_pct < 0 ? "−" : ""}${Math.abs(m.max_drawdown_pct).toFixed(2)}%` : null}
          tone={m?.max_drawdown_pct ? -1 : undefined} info="Largest fall from a peak of the equity curve." />
      </section>

      <div className="mb-4 grid gap-4 min-[1180px]:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel title="Portfolio vs Nifty 50">
          {r && r.curve.length >= 2 ? <VsChart curve={r.curve} /> : <Empty h={260}>{r?.notes[0] ?? "No data yet"}</Empty>}
        </Panel>
        <Panel title="Allocation by sector">
          {r && r.sectors.length ? <Sectors r={r} rs={rs} /> : <Empty h={260}>No open positions</Empty>}
        </Panel>
      </div>

      <EdgeSection e={r?.edge} />

      <Panel title="Call scorecard">
        <Scorecard r={r} />
      </Panel>
    </div>
  );
}

export function Metric({ label, value, tone, info }: { label: string; value: string | null; tone?: number | null; info: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <div tabIndex={0} className="min-w-0 border-hairline px-4 py-3 [&:not(:last-child)]:border-r max-[699px]:[&:nth-child(2n)]:border-r-0 min-[700px]:max-[1599px]:[&:nth-child(3n)]:border-r-0 max-[699px]:[&:nth-child(-n+4)]:border-b min-[700px]:max-[1599px]:[&:nth-child(-n+3)]:border-b">
          <div className="text-[12px] text-fg-2">{label}</div>
          {value == null ? <div className="mt-1 text-[13px] leading-7 text-fg-3">No data yet</div>
            : <div className={cn("num mt-1 truncate text-[20px] leading-7", tone == null || tone === 0 ? "text-fg" : tone > 0 ? "text-bull" : "text-bear")}>{value}</div>}
        </div>
      </TooltipTrigger>
      <TooltipContent side="bottom" className="max-w-[260px]">{info}</TooltipContent>
    </Tooltip>
  );
}

export function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="min-w-0 rounded-sm border border-hairline bg-panel">
      <h3 className="flex h-9 items-center border-b border-hairline px-3 text-[12px] font-medium text-fg-2">{title}</h3>
      {children}
    </section>
  );
}

export function Empty({ h, children }: { h: number; children: React.ReactNode }) {
  return <div className="grid place-items-center px-4 text-center text-[12px] text-fg-3" style={{ height: h }}>{children}</div>;
}

// Both lines rebased to 100 on the first day, so they share one axis.
function VsChart({ curve }: { curve: CurvePoint[] }) {
  const [theme] = useTheme();
  const box = useRef<HTMLDivElement>(null);
  const last = curve[curve.length - 1];
  const [hover, setHover] = useState<{ p: number; n: number | null; date: string } | null>(null);
  useEffect(() => {
    const k = chartColors();
    const c: IChartApi = createChart(box.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: k.muted, fontFamily: k.font, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: k.grid } },
      rightPriceScale: { borderColor: k.border }, timeScale: { borderColor: k.border },
      crosshair: { mode: CrosshairMode.Magnet }, handleScroll: false, handleScale: false,
    });
    const nifty = c.addSeries(LineSeries, { color: k.muted, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 4 });
    const port = c.addSeries(LineSeries, { color: k.accent, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 4 });
    nifty.setData(curve.filter((x) => x.nifty != null).map((x) => ({ time: x.date as Time, value: x.nifty! })));
    port.setData(curve.map((x) => ({ time: x.date as Time, value: x.portfolio })));
    c.timeScale().fitContent();
    const byDate = new Map(curve.map((x) => [x.date, x]));
    c.subscribeCrosshairMove((e) => {
      const pt = e.time ? byDate.get(String(e.time)) : undefined;
      setHover(pt ? { p: pt.portfolio, n: pt.nifty, date: pt.date } : null);
    });
    return () => c.remove();
  }, [curve, theme]);
  const shown = hover ?? { p: last.portfolio, n: last.nifty, date: last.date };
  return (
    <div className="p-3">
      <div className="mb-2 flex flex-wrap items-center gap-x-5 gap-y-1 text-[12px]">
        <Key swatch="bg-cta" label="Portfolio" value={shown.p} />
        <Key swatch="bg-fg-3" label="Nifty 50" value={shown.n} />
        <span className="text-[11px] text-fg-3">Start = 100</span>
        <span className="num ml-auto text-[11px] text-fg-3">{new Date(shown.date).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" })}</span>
      </div>
      <div ref={box} className="h-[240px]" role="img" aria-label={`Portfolio ${last.portfolio} vs Nifty 50 ${last.nifty ?? "–"}, both rebased to 100`} />
    </div>
  );
}

function Key({ swatch, label, value }: { swatch: string; label: string; value: number | null }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={cn("h-0.5 w-3 rounded-full", swatch)} aria-hidden />
      <span className="text-fg-2">{label}</span>
      <span className="num text-fg">{value == null ? "–" : value.toFixed(1)}</span>
    </span>
  );
}

function Sectors({ r, rs }: { r: Report; rs: (n: number) => string }) {
  const max = Math.max(...r.sectors.map((s) => s.pct));
  return (
    <ul className="px-3 py-2">
      {r.sectors.map((s) => (
        <li key={s.sector} className="py-1.5" title={s.symbols.join(", ")}>
          <div className="flex items-baseline justify-between gap-3 text-[12px]">
            <span className="truncate text-fg">{s.sector}</span>
            <span className="num shrink-0 text-fg-2">{rs(s.value)} <span className="ml-1 text-fg">{s.pct.toFixed(1)}%</span></span>
          </div>
          <div className="mt-1 h-1.5 rounded-full bg-elevated">
            <div className="h-full rounded-full bg-cta" style={{ width: `${(s.pct / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

const cc = columnHelper<CallOutcome>();
const px = (n: number | null) => (n == null ? "–" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const dd = (s: string | null) => (s ? new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : "–");
const OUTCOME = {
  hit: { icon: CircleCheck, label: "Hit", cls: "text-bull" },
  miss: { icon: CircleX, label: "Miss", cls: "text-bear" },
  open: { icon: CircleDashed, label: "Open", cls: "text-fg-3" },
} as const;
const callColumns = [
  cc.accessor("as_of", { header: "Called", cell: (c) => dd(c.getValue()) }),
  cc.accessor("symbol", { header: "Symbol", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
  cc.accessor((r) => setupName(r.setup), { id: "setup", header: "Setup" }),
  cc.accessor("entry", { header: "Entry", meta: { numeric: true }, cell: (c) => px(c.getValue()) }),
  cc.accessor("stop", { header: "Stop", meta: { numeric: true }, cell: (c) => px(c.getValue()) }),
  cc.accessor("target", { header: "Target", meta: { numeric: true }, cell: (c) => px(c.getValue()) }),
  cc.accessor("outcome", {
    header: "Outcome",
    cell: (c) => { const o = OUTCOME[c.getValue()]; const I = o.icon; return <span className={cn("flex items-center gap-1.5", o.cls)}><I size={13} strokeWidth={1.5} />{o.label}</span>; },
  }),
  cc.accessor("closed_on", { header: "Decided", cell: (c) => dd(c.getValue()) }),
];

function Scorecard({ r }: { r: Report | null }) {
  const s = r?.scorecard;
  const done = s ? s.hits + s.misses : 0;
  return (
    <div>
      <div className="grid grid-cols-2 border-b border-hairline min-[900px]:grid-cols-[1fr_1fr_2fr]">
        <Rate label="Hit rate" v={s?.hit_rate_pct} tone="text-bull" />
        <Rate label="Miss rate" v={s?.miss_rate_pct} tone="text-bear" />
        <div className="col-span-2 flex flex-col justify-center gap-2 border-t border-hairline px-4 py-3 min-[900px]:col-span-1 min-[900px]:border-t-0 min-[900px]:border-l">
          <div className="flex h-2 gap-0.5" aria-hidden>
            {done ? <>
              <div className="rounded-full bg-bull-mark" style={{ width: `${(s!.hits / done) * 100}%` }} />
              <div className="rounded-full bg-bear-mark" style={{ width: `${(s!.misses / done) * 100}%` }} />
            </> : <div className="w-full rounded-full bg-elevated" />}
          </div>
          <div className="num flex flex-wrap gap-x-4 text-[11px] text-fg-2">
            <span>{s?.total ?? 0} calls</span><span className="text-bull">{s?.hits ?? 0} hit</span><span className="text-bear">{s?.misses ?? 0} miss</span><span>{s?.open ?? 0} open</span>
          </div>
        </div>
      </div>
      <div className="border-b border-hairline"><BySetup what="Calls" items={(s?.calls ?? []).map((c) => ({ setup: c.setup, right: c.outcome === "open" ? null : c.outcome === "hit" }))} /></div>
      <DataTable className="min-w-[700px] table-fixed" dense data={s?.calls ?? []} columns={callColumns} rowKey={(c) => `${c.symbol}${c.as_of}${c.entry}`}
        initialSort={[{ id: "as_of", desc: true }]} empty="No calls yet" />
    </div>
  );
}

function Rate({ label, v, tone }: { label: string; v: number | null | undefined; tone: string }) {
  return (
    <div className="border-hairline px-4 py-3 [&:first-child]:border-r">
      <div className="text-[12px] text-fg-2">{label}</div>
      {v == null ? <div className="mt-1 text-[13px] leading-7 text-fg-3">No data yet</div>
        : <div className={cn("num mt-1 text-[20px] leading-7", tone)}>{v.toFixed(1)}%</div>}
    </div>
  );
}

// ---- Expectancy, drawdown, audit and runway ----
const pct1 = (n: number, signed = true) => `${signed ? (n > 0 ? "+" : n < 0 ? "−" : "") : ""}${Math.abs(n).toFixed(1)}%`;
const rv = (n: number, signed = false) => `${signed ? (n > 0 ? "+" : n < 0 ? "−" : "") : ""}${Math.abs(n).toFixed(2)}R`;

function EdgeSection({ e }: { e: Edge | undefined }) {
  return (
    <>
      <div className="mb-4 grid gap-4 min-[1180px]:grid-cols-2">
        <Panel title="Cumulative R">
          {e && e.r_curve.length >= 2 ? <ZeroChart points={e.r_curve.map((x) => ({ date: x.date, v: x.r }))} unit="R" label="Cumulative R" />
            : <Empty h={200}>No closed trades yet</Empty>}
        </Panel>
        <Panel title="Drawdown">
          {e && e.drawdown.length >= 2 ? <ZeroChart points={e.drawdown.map((x) => ({ date: x.date, v: x.dd }))} unit="%" label="Drawdown from peak" />
            : <Empty h={200}>No data yet</Empty>}
        </Panel>
      </div>
      <div className="mb-4 grid gap-4 min-[700px]:grid-cols-2 min-[1440px]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)_minmax(0,2fr)]">
        <div className="min-w-0 min-[700px]:max-[1439px]:col-span-2"><Panel title={`Last ${e?.audit.target ?? 50} trades`}><Audit e={e} /></Panel></div>
        <Panel title="Recovery"><RecoveryList e={e} /></Panel>
        <Panel title="Loss-streak runway"><RunwayList e={e} /></Panel>
      </div>
    </>
  );
}

function Audit({ e }: { e: Edge | undefined }) {
  const a = e?.audit;
  const has = !!a && a.trades > 0;
  const neg = has && a!.expectancy_r != null && a!.expectancy_r < 0;
  const fig = (label: string, v: string | null, tone?: string) => (
    <div className="border-hairline px-4 py-3 max-[699px]:[&:nth-child(-n+2)]:border-b max-[699px]:[&:nth-child(odd)]:border-r min-[700px]:[&:not(:last-child)]:border-r">
      <div className="text-[12px] text-fg-2">{label}</div>
      {v == null ? <div className="mt-1 text-[13px] leading-7 text-fg-3">No data yet</div>
        : <div className={cn("num mt-1 text-[20px] leading-7", tone ?? "text-fg")}>{v}</div>}
    </div>
  );
  return (
    <div>
      <div className="grid grid-cols-2 border-b border-hairline min-[700px]:grid-cols-4">
        {fig("Win rate", has && a!.win_rate_pct != null ? `${a!.win_rate_pct.toFixed(1)}%` : null)}
        {fig("Average win", has && a!.avg_win_r != null ? rv(a!.avg_win_r, true) : null, "text-bull")}
        {fig("Average loss", has && a!.avg_loss_r != null ? rv(-a!.avg_loss_r, true) : null, "text-bear")}
        {fig("Expectancy per trade", has && a!.expectancy_r != null ? rv(a!.expectancy_r, true) : null,
          !has || a!.expectancy_r == null || a!.expectancy_r === 0 ? undefined : a!.expectancy_r > 0 ? "text-bull" : "text-bear")}
      </div>
      <dl className="flex flex-col gap-1.5 px-4 py-3 text-[12px]">
        <KV k="Trades in sample" v={a ? `${a.trades} of ${a.target}` : "0"} note={a && a.trades > 0 && a.trades < a.target ? "too few to judge" : undefined} />
        <KV k="Break-even win rate" v={has && a!.breakeven_win_rate_pct != null ? `${a!.breakeven_win_rate_pct.toFixed(1)}%` : "–"}
          note={has && a!.avg_win_r != null && a!.avg_loss_r != null ? `at ${a!.avg_win_r.toFixed(2)} : ${a!.avg_loss_r.toFixed(2)}` : undefined} />
        <KV k="Wins / losses" v={has ? `${a!.wins} / ${a!.losses}` : "–"} />
      </dl>
      {neg && (
        <div className="mx-4 mb-3 rounded-sm bg-warn-tint px-2.5 py-2 text-[12px] leading-snug text-warn" role="status">
          Expectancy is negative. Check exits and stops before the entry: {a!.early_exits} early {a!.early_exits === 1 ? "exit" : "exits"}, {a!.moved_stops} moved {a!.moved_stops === 1 ? "stop" : "stops"} in these trades.
        </div>
      )}
    </div>
  );
}

function RecoveryList({ e }: { e: Edge | undefined }) {
  const r = e?.recovery;
  return (
    <dl className="flex flex-col gap-1.5 px-4 py-3 text-[12px]">
      <KV k="Drawdown now" v={r?.current_drawdown_pct != null ? pct1(r.current_drawdown_pct) : "–"} tone={r?.current_drawdown_pct ? "text-bear" : undefined} />
      <KV k="Gain to get back" v={r?.recovery_needed_pct != null ? pct1(r.recovery_needed_pct) : "–"} strong />
      <div className="my-1 border-t border-hairline" />
      <KV k="Worst drawdown" v={r?.max_drawdown_pct != null ? pct1(r.max_drawdown_pct) : "–"} tone={r?.max_drawdown_pct ? "text-bear" : undefined} />
      <KV k="Gain it needed" v={r?.max_recovery_pct != null ? pct1(r.max_recovery_pct) : "–"} />
    </dl>
  );
}

function RunwayList({ e }: { e: Edge | undefined }) {
  const w = e?.runway;
  if (!w) return <Empty h={140}>No data yet</Empty>;
  return (
    <dl className="flex flex-col gap-1.5 px-4 py-3 text-[12px]">
      <KV k="Risk per trade" v={`${w.risk_pct.toFixed(2)}%`} strong />
      <KV k="Losses left today" v={String(w.losses_left_today)} note={`${w.daily_limit_r.toFixed(0)}R limit`} tone={w.losses_left_today === 0 ? "text-bear" : undefined} />
      <KV k="Losses left this week" v={String(w.losses_left_week)} note={`${w.weekly_limit_r.toFixed(0)}R limit`} tone={w.losses_left_week === 0 ? "text-bear" : undefined} />
      {w.pause_after_losses > 0 && <KV k="Step away after" v={`${w.pause_after_losses} losses`} note="in a row" />}
      <div className="my-1 border-t border-hairline" />
      <KV k={`${w.streak_shown} losses in a row`} v={pct1(-w.streak_fall_pct)} tone="text-bear" />
      <KV k="Likely worst streak, 100 trades" v={w.plan_streak != null ? `${w.plan_streak} losses` : "–"}
        note={w.plan_streak_fall_pct != null ? pct1(-w.plan_streak_fall_pct) : "needs 10 trades"} />
    </dl>
  );
}

export function KV({ k, v, note, tone, strong }: { k: string; v: string; note?: string; tone?: string; strong?: boolean }) {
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

// A line around zero: above in the bull colour, below in the bear colour (cumulative R; drawdown sits at or below 0).
export function ZeroChart({ points, unit, label }: { points: { date: string; v: number }[]; unit: "R" | "%"; label: string }) {
  const [theme] = useTheme();
  const box = useRef<HTMLDivElement>(null);
  const last = points[points.length - 1];
  const [hover, setHover] = useState<{ v: number; date: string } | null>(null);
  useEffect(() => {
    const k = chartColors();
    const tint = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    const c: IChartApi = createChart(box.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: k.muted, fontFamily: k.font, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: k.grid } },
      rightPriceScale: { borderColor: k.border }, timeScale: { borderColor: k.border },
      crosshair: { mode: CrosshairMode.Magnet }, handleScroll: false, handleScale: false,
      localization: { priceFormatter: (p: number) => `${p.toFixed(unit === "R" ? 1 : 0)}${unit}` },
    });
    const s = c.addSeries(BaselineSeries, {
      baseValue: { type: "price", price: 0 }, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 4,
      topLineColor: k.bull, topFillColor1: tint("--bull-tint"), topFillColor2: tint("--bull-tint"),
      bottomLineColor: k.bear, bottomFillColor1: tint("--bear-tint"), bottomFillColor2: tint("--bear-tint"),
    });
    s.setData(points.map((x) => ({ time: x.date as Time, value: x.v })));
    c.timeScale().fitContent();
    const byDate = new Map(points.map((x) => [x.date, x]));
    c.subscribeCrosshairMove((ev) => {
      const pt = ev.time ? byDate.get(String(ev.time)) : undefined;
      setHover(pt ? { v: pt.v, date: pt.date } : null);
    });
    return () => c.remove();
  }, [points, theme, unit]);
  const shown = hover ?? last;
  const text = unit === "R" ? rv(shown.v, true) : pct1(shown.v);
  return (
    <div className="p-3">
      <div className="mb-2 flex items-center gap-2 text-[12px]">
        <span className="text-fg-2">{label}</span>
        <span className={cn("num", shown.v > 0 ? "text-bull" : shown.v < 0 ? "text-bear" : "text-fg")}>{text}</span>
        <span className="num ml-auto text-[11px] text-fg-3">{new Date(shown.date).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" })}</span>
      </div>
      <div ref={box} className="h-[180px]" role="img" aria-label={`${label} ${text}`} />
    </div>
  );
}
