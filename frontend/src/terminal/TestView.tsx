// Test: replay the live setup over a past period (backend app/backtest), next to a few other setups. Pick the time, the
// stocks and the starting amount. The money here is made up by the tester, so it is not covered by Hide amounts.
import { useEffect, useRef, useState } from "react";
import { ColorType, CrosshairMode, LineSeries, LineStyle, createChart, type Time } from "lightweight-charts";
import { TriangleAlert } from "lucide-react";
import DataTable, { columnHelper } from "@/components/DataTable";
import { chartColors } from "@/components/chartTheme";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { SutraLoader } from "../brand/SutraMark";
import { useTheme } from "../theme";
import type { ExitReason, TestLine, TestResult, TestRuleRow, TestTrade } from "../types";
import { Empty, KV, Metric, Panel, ZeroChart } from "./ReportView";

const TIMES: [number, string][] = [[3, "3 months"], [6, "6 months"], [12, "1 year"], [24, "2 years"]];
const STOCKS: [string, string][] = [["nifty50", "Nifty 50"], ["nifty100", "Nifty 100"], ["nifty250", "Nifty 250"], ["nifty500", "Nifty 500"]];
const MIN = 1_000, MAX = 1_000_000_000;

const sign = (n: number) => (n > 0 ? "+" : n < 0 ? "−" : "");
const inr = (n: number, signed = false) => `${signed ? sign(n) : n < 0 ? "−" : ""}₹${Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const paise = (n: number) => `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const pc = (n: number, signed = true) => `${signed ? sign(n) : n < 0 ? "−" : ""}${Math.abs(n).toFixed(2)}%`;
const rr = (n: number) => `${sign(n)}${Math.abs(n).toFixed(2)}R`;
const px = (n: number | null) => (n == null ? "–" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const whole = (n: number | null) => (n == null ? "–" : `${n.toFixed(0)}%`);
const day = (s: string) => new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
const toneOf = (n: number | null | undefined) => (n == null || n === 0 ? undefined : n > 0 ? "text-bull" : "text-bear");

// Two years are compared year by year, a shorter period by its halves.
type Halves = [string, string];
const halvesOf = (r: TestResult): Halves => (r.days > 500 ? ["1st year", "2nd year"] : ["1st half", "2nd half"]);

// The last test stays on screen when you leave the tab and come back.
let kept = { months: 24, universe: "nifty500", amount: "100000", result: null as TestResult | null, tested: { months: 24, universe: "nifty500", amount: 100_000 } };

export default function TestView() {
  const [months, setMonths] = useState(kept.months);
  const [universe, setUniverse] = useState(kept.universe);
  const [amount, setAmount] = useState(kept.amount);
  const [r, setR] = useState<TestResult | null>(kept.result);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const tested = useRef(kept.tested);
  useEffect(() => { kept = { months, universe, amount, result: r, tested: tested.current }; }, [months, universe, amount, r]);

  const value = Number(amount || 0);
  const amountError = value < MIN ? `Enter at least ${inr(MIN)}` : value > MAX ? `Enter at most ${inr(MAX)}` : "";
  const scroller = useRef<HTMLDivElement>(null);
  // Another rule set replays the test on screen, not what the inputs were changed to since.
  const pick = async (rules: string) => {
    if (!r || busy || rules === r.rules) return;
    setError("");
    try { setR(await api.backtest(tested.current.months, tested.current.universe, tested.current.amount, rules)); scroller.current?.scrollTo({ top: 0 }); }
    catch (x) { setError(x instanceof Error ? x.message : String(x)); }
  };
  const run = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (amountError || busy) return;
    tested.current = { months, universe, amount: value };
    setBusy(true); setError("");
    try { setR(await api.backtest(months, universe, value)); }
    catch (x) { setR(null); setError(x instanceof Error ? x.message : String(x)); }
    finally { setBusy(false); }
  };
  // The live setup is on screen as soon as the tab opens.
  const opened = useRef(false);
  useEffect(() => { if (!opened.current && !r) run(); opened.current = true; }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div ref={scroller} className="h-full overflow-auto p-4">
      <h2 className="sr-only">Test the strategy</h2>
      <form onSubmit={run} className="mb-4 flex flex-wrap items-end gap-x-5 gap-y-3 rounded-sm border border-hairline bg-panel px-4 py-3">
        <Choice label="Time" value={months} options={TIMES} onChange={setMonths} />
        <Choice label="Stocks" value={universe} options={STOCKS} onChange={setUniverse} />
        <label className="flex flex-col gap-1.5">
          <span className="text-[12px] text-fg-2">Starting amount</span>
          <span className={cn("flex h-8 w-[168px] items-center rounded-sm border bg-panel px-2.5 focus-within:border-cta", amountError ? "border-bear" : "border-hairline-strong")}>
            <span className="num text-[13px] text-fg-3">₹</span>
            <input inputMode="numeric" autoComplete="off" value={amount ? Number(amount).toLocaleString("en-IN") : ""} aria-invalid={!!amountError} aria-describedby="amount-error"
              onChange={(e) => setAmount(e.target.value.replace(/\D/g, "").slice(0, 10))}
              className="num ml-1 w-full min-w-0 bg-transparent text-[13px] text-fg outline-none" />
          </span>
        </label>
        <button type="submit" disabled={busy || !!amountError}
          className="h-8 rounded-sm bg-cta-fill px-4 text-[13px] font-medium text-[var(--on-accent)] transition-colors hover:bg-cta-fill/90 disabled:opacity-60">
          Run test
        </button>
        <p id="amount-error" role="alert" className={cn("text-[12px] leading-8 text-bear", !amountError && "hidden")}>{amountError}</p>
      </form>

      {busy ? <div className="grid h-[320px] place-items-center"><SutraLoader label="Running the test" /></div>
        : error ? <p role="alert" className="px-1 text-[13px] text-bear">{error}</p>
        : !r ? <Empty h={320}>Pick the time, stocks and amount, then run the test.</Empty>
        : r.status === "preparing" ? <Preparing r={r} />
        : <Result r={r} onRules={pick} />}
    </div>
  );
}

function Choice<T extends string | number>({ label, value, options, onChange }: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[12px] text-fg-2">{label}</span>
      <div role="radiogroup" aria-label={label} className="flex h-8 rounded-sm border border-hairline-strong">
        {options.map(([v, l], i) => (
          <button key={v} type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)}
            className={cn("whitespace-nowrap px-3 text-[13px] text-fg-2 transition-colors hover:text-fg", i > 0 && "border-l border-hairline", value === v && "bg-cta-tint font-medium text-fg")}>{l}</button>
        ))}
      </div>
    </div>
  );
}

function Preparing({ r }: { r: TestResult }) {
  return (
    <Empty h={320}>
      <span className="flex flex-col items-center gap-3 text-fg-2">
        <span className="max-w-[420px] text-[13px] leading-relaxed">{r.message}</span>
        {r.stocks_total > 0 && <span className="num text-[12px] text-fg-3">{r.stocks_ready} of {r.stocks_total} stocks ready</span>}
      </span>
    </Empty>
  );
}

function Result({ r, onRules }: { r: TestResult; onRules: (rules: string) => void }) {
  const label = STOCKS.find(([k]) => k === r.universe)?.[1] ?? r.universe;
  const closed = r.trades - r.open_trades;
  const about = r.compare.find((x) => x.key === r.rules)?.about;
  return (
    <>
      <p className="mb-3 flex flex-wrap gap-x-4 gap-y-1 px-1 text-[12px] text-fg-2">
        <span className="text-fg">{label}, {r.stocks} stocks</span>
        <span className="num">{r.start && day(r.start)} to {r.end && day(r.end)}</span>
        <span className="num">{inr(r.amount)} start</span>
        <span><span className="num">{r.risk_pct}%</span> risk per trade</span>
      </p>
      <div className="mb-3 px-1">
        <h3 className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[15px] font-medium text-fg">
          {r.rules_label}
          {r.rules !== r.live && <button type="button" onClick={() => onRules(r.live)} className="text-[12px] font-normal text-cta">Back to the live setup</button>}
        </h3>
        {about && <p className="mt-0.5 max-w-[95ch] text-[12px] leading-relaxed text-fg-2">{about}</p>}
      </div>
      {r.warnings.length > 0 && (
        <div role="status" className="mb-4 flex gap-2.5 rounded-sm bg-warn-tint px-3 py-2.5 text-[13px] leading-snug text-warn">
          <TriangleAlert size={15} strokeWidth={1.5} className="mt-0.5 shrink-0" />
          <div className="flex flex-col gap-1">{r.warnings.map((w) => <p key={w}>{w}</p>)}</div>
        </div>
      )}

      <section aria-label="Result" className="mb-4 grid grid-cols-2 rounded-sm border border-hairline bg-panel min-[700px]:grid-cols-3 min-[1600px]:grid-cols-6">
        <Metric label="Profit after charges" value={inr(r.net_profit, true)} tone={r.net_profit} info={`${inr(r.amount)} became ${inr(r.end_value)}, a return of ${pc(r.return_pct)}. Trades still open count at their last close.`} />
        <Metric label="CAGR" value={r.cagr_pct == null ? "–" : pc(r.cagr_pct)} tone={r.cagr_pct} info={r.cagr_pct == null ? "Needs at least 90 days." : "Yearly growth of the whole account, idle cash included."} />
        <Metric label="XIRR" value={r.xirr_pct == null ? "–" : pc(r.xirr_pct)} tone={r.xirr_pct} info={r.xirr_pct == null ? (r.days < 90 ? "Needs at least 90 days." : "Needs at least one trade.") : `Yearly return of the money while it was in stocks, from the date of every buy and sale. On average ${r.exposure_pct.toFixed(0)}% was in stocks.`} />
        <Metric label="Max drawdown" value={r.max_drawdown_pct == null ? "–" : pc(r.max_drawdown_pct)} tone={r.max_drawdown_pct ? -1 : undefined} info={`Largest fall from a peak: ${inr(r.max_drawdown_rs)}, on daily closing values.${r.fall?.nifty_pct != null ? ` From ${day(r.fall.start)} to ${day(r.fall.end)}, while the Nifty 50 moved ${pc(r.fall.nifty_pct)}.` : ""}`} />
        <Metric label="Trades" value={String(r.trades)} info={r.open_trades ? `${closed} closed, ${r.open_trades} still open.` : "Every trade is closed."} />
        <Metric label="Win rate" value={r.win_rate_pct == null ? "–" : `${r.win_rate_pct.toFixed(1)}%`} info={closed ? `${r.wins} won, ${r.losses} lost, after charges.` : "No closed trades yet."} />
      </section>

      <div className="mb-4 grid gap-4 min-[1180px]:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel title="Account value"><ValueChart r={r} /></Panel>
        <Panel title="Charges"><ChargeList r={r} /></Panel>
      </div>

      {r.updating && <p role="status" className="mb-4 px-1 text-[12px] text-warn">{r.updating}</p>}
      <div className="mb-4">
        <Panel title="Compare setups"><Compare r={r} onRules={onRules} /></Panel>
      </div>

      {r.trades > 0 && (
        <div className="mb-4 grid gap-4 min-[700px]:grid-cols-2 min-[1180px]:grid-cols-3">
          <Panel title="Profit and loss">
            <dl className="flex flex-col gap-1.5 px-4 py-3 text-[12px]">
              <KV k="Average win" v={r.avg_win == null ? "–" : inr(r.avg_win, true)} note={r.avg_win_r == null ? undefined : rr(r.avg_win_r)} tone={toneOf(r.avg_win)} />
              <KV k="Average loss" v={r.avg_loss == null ? "–" : inr(r.avg_loss, true)} note={r.avg_loss_r == null ? undefined : rr(r.avg_loss_r)} tone={toneOf(r.avg_loss)} />
              <KV k="Best trade" v={r.best == null ? "–" : inr(r.best, true)} tone={toneOf(r.best)} />
              <KV k="Worst trade" v={r.worst == null ? "–" : inr(r.worst, true)} tone={toneOf(r.worst)} />
              <KV k="Expectancy per trade" v={r.expectancy_r == null ? "–" : rr(r.expectancy_r)} tone={toneOf(r.expectancy_r)} note={closed > 0 && closed < 30 ? "too few trades to judge" : undefined} />
              <KV k="Profit factor" v={r.profit_factor == null ? "–" : r.profit_factor.toFixed(2)} note={r.profit_factor == null && r.wins > 0 ? "no losing trade" : undefined} />
            </dl>
          </Panel>
          <Panel title="Trading">
            <dl className="flex flex-col gap-1.5 px-4 py-3 text-[12px]">
              <KV k="Won / lost / open" v={`${r.wins} / ${r.losses} / ${r.open_trades}`} />
              <KV k="Longest losing streak" v={`${r.losing_streak} ${r.losing_streak === 1 ? "trade" : "trades"}`} />
              <KV k="Average time held" v={r.avg_days_held == null ? "–" : `${Math.round(r.avg_days_held)} days`} />
              <KV k="Buy calls" v={String(r.calls)} />
              <KV k="Not enough free money" v={String(r.no_money)} />
              <KV k="Money in stocks, average" v={`${r.exposure_pct.toFixed(1)}%`} />
              <KV k="Return" v={pc(r.return_pct)} tone={toneOf(r.return_pct)} />
              <KV k="Nifty 50 return" v={r.nifty_return_pct == null ? "–" : pc(r.nifty_return_pct)} tone={toneOf(r.nifty_return_pct)} />
            </dl>
          </Panel>
          <div className="min-w-0 min-[700px]:max-[1179px]:col-span-2"><Panel title="Drawdown"><ZeroChart points={r.curve.map((x) => ({ date: x.date, v: x.drawdown }))} unit="%" label="Below the peak" /></Panel></div>
        </div>
      )}

      <div className="mb-4"><Panel title="Month by month"><Months r={r} /></Panel></div>

      <Panel title="Trades">
        <DataTable className="min-w-[860px]" data={r.rows} columns={columns} rowKey={(t) => `${t.symbol}${t.opened}`} initialSort={[{ id: "opened", desc: true }]}
          empty="No trades in this test" />
      </Panel>
      <p className="mt-3 max-w-[85ch] px-1 text-[12px] leading-relaxed text-fg-3">
        Uses today's index members for the whole period, so stocks that dropped out of the index are missing and results can look better than they would have been.
        Market orders fill 0.1% worse than the price shown. Buys that free cash would cut to less than half their size are skipped. Dividends and income tax are not included.
      </p>
    </>
  );
}

// Setups are solid lines and indexes dashed ones. Each keeps its colour whichever others are shown.
const SETUP_COLOURS = ["--accent-cta", "--series-2", "--series-3", "--series-4", "--series-5", "--series-6"];
const INDEX_COLOURS: Record<string, string> = { nifty50: "--fg-3", nifty500: "--series-7", midcap150: "--series-8", smallcap250: "--series-2", momentum30: "--series-3" };
let shownIndexes = ["nifty50", "nifty500"], shownSetups: string[] = [];

function ValueChart({ r }: { r: TestResult }) {
  const [theme] = useTheme();
  const box = useRef<HTMLDivElement>(null);
  const lines: TestLine[] = r.lines.some((x) => x.key === r.rules) ? r.lines : [{ key: r.rules, label: r.rules_label, index: false, values: r.curve.map((x) => x.value) }, ...r.lines];
  const setups = lines.filter((x) => !x.index), indexes = lines.filter((x) => x.index);
  const colour = (x: TestLine) => (x.index ? INDEX_COLOURS[x.key] : SETUP_COLOURS[setups.indexOf(x) % SETUP_COLOURS.length]);
  const [shown, setShown] = useState(() => new Set([r.rules, ...shownSetups, ...shownIndexes]));
  useEffect(() => setShown((s) => new Set([...s, r.rules])), [r.rules]);
  useEffect(() => { shownIndexes = indexes.length ? indexes.filter((x) => shown.has(x.key)).map((x) => x.key) : shownIndexes; shownSetups = setups.filter((x) => shown.has(x.key) && x.key !== r.rules).map((x) => x.key); });
  const [at, setAt] = useState<number | null>(null);
  const drawn = lines.filter((x) => shown.has(x.key));
  const drawnKeys = drawn.map((x) => x.key).join();
  useEffect(() => {
    const k = chartColors(), css = getComputedStyle(document.documentElement);
    const c = createChart(box.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: k.muted, fontFamily: k.font, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: k.grid } },
      rightPriceScale: { borderColor: k.border }, timeScale: { borderColor: k.border },
      crosshair: { mode: CrosshairMode.Magnet }, handleScroll: false, handleScale: false,
      localization: { priceFormatter: (p: number) => Math.round(p).toLocaleString("en-IN") },
    });
    for (const x of [...drawn].sort((a, b) => Number(a.key === r.rules) - Number(b.key === r.rules))) { // the setup on screen is drawn last, on top
      c.addSeries(LineSeries, { color: css.getPropertyValue(colour(x)).trim(), lineWidth: 2, lineStyle: x.index ? LineStyle.Dashed : LineStyle.Solid, priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 4 })
        .setData(r.curve.flatMap((p, i) => (x.values[i] == null ? [] : [{ time: p.date as Time, value: x.values[i]! }])));
    }
    c.timeScale().fitContent();
    const by = new Map(r.curve.map((p, i) => [p.date, i]));
    c.subscribeCrosshairMove((e) => setAt(e.time ? by.get(String(e.time)) ?? null : null));
    return () => c.remove();
  }, [r, theme, drawnKeys]); // eslint-disable-line react-hooks/exhaustive-deps
  const i = at ?? r.curve.length - 1;
  const toggle = (key: string) => setShown((s) => { const n = new Set(s); if (!n.delete(key)) n.add(key); return n; });
  const group = (name: string, rows: TestLine[]) => rows.length > 0 && (
    <div role="group" aria-label={name} className="flex items-start">
      <span className="w-[60px] shrink-0 text-[12px] leading-7 text-fg-2">{name}</span>
      <div className="flex flex-wrap gap-1.5">
      {rows.map((x) => {
        const on = shown.has(x.key);
        return (
          <button key={x.key} type="button" aria-pressed={on} onClick={() => toggle(x.key)}
            className={cn("flex h-7 items-center gap-2 rounded-sm border px-2 text-[12px] transition-colors", on ? "border-hairline-strong bg-elevated text-fg" : "border-hairline text-fg-2 hover:text-fg")}>
            <span aria-hidden className={cn("w-4 border-t-2", x.index && "border-dashed", !on && "opacity-40")} style={{ borderColor: `var(${colour(x)})` }} />
            {x.label}
            {on && <span className="num">{x.values[i] == null ? "–" : inr(x.values[i]!)}</span>}
          </button>
        );
      })}
      </div>
    </div>
  );
  const all = lines.every((x) => shown.has(x.key));
  return (
    <div className="p-3">
      <div className="mb-3 flex flex-col gap-2">
        {group("Setups", setups)}
        {group("Indexes", indexes)}
        <div className="flex items-center justify-between text-[12px]">
          <button type="button" onClick={() => setShown(new Set(all ? [r.rules, "nifty50"] : lines.map((x) => x.key)))} className="text-cta">{all ? "Show fewer lines" : "Show all lines"}</button>
          <span className="num text-[11px] text-fg-3">{day(r.curve[i].date)}</span>
        </div>
      </div>
      <div ref={box} className="h-[280px]" role="img" aria-label={`What ${inr(r.amount)} became: ${drawn.map((x) => `${x.label} ${x.values.at(-1) == null ? "not known" : inr(x.values.at(-1)!)}`).join(", ")}`} />
    </div>
  );
}

function ChargeList({ r }: { r: TestResult }) {
  const c = r.charges;
  return (
    <dl className="flex flex-col gap-1.5 px-4 py-3 text-[12px]">
      <KV k="Brokerage" v={paise(c.brokerage)} note="free on delivery" />
      <KV k="STT" v={paise(c.stt)} note="0.1% buy and sell" />
      <KV k="Stamp duty" v={paise(c.stamp)} note="0.015% on buys" />
      <KV k="DP charge" v={paise(c.dp)} note="₹15.34 a stock per sell day" />
      <KV k="NSE charge" v={paise(c.exchange)} note="0.00307%" />
      <KV k="GST" v={paise(c.gst)} note="18% on NSE and SEBI" />
      <KV k="SEBI fee" v={paise(c.sebi)} note="₹10 a crore" />
      <div className="my-1 border-t border-hairline" />
      <KV k="Total charges" v={paise(r.charges_total)} strong />
      <KV k="Profit before charges" v={inr(r.gross_profit, true)} tone={toneOf(r.gross_profit)} />
      <KV k="Profit after charges" v={inr(r.net_profit, true)} tone={toneOf(r.net_profit)} strong />
    </dl>
  );
}

// The live setup first. Picking a row shows its full result; live calls don't change.
function Compare({ r, onRules }: { r: TestResult; onRules: (rules: string) => void }) {
  const halves = halvesOf(r);
  const isIndex = (x: TestRuleRow) => r.indexes.includes(x);
  const gain = (key: "net_profit" | "return_pct" | "first_half_pct" | "second_half_pct" | "xirr_pct", header: string) =>
    rc.accessor(key, { header, meta: { numeric: true }, cell: (c) => { const v = c.getValue(); return v == null ? "–" : <span className={toneOf(v)}>{key === "net_profit" ? inr(v, true) : pc(v)}</span>; } });
  const cols = [
    rc.accessor("label", { header: "Setup", enableSorting: false, meta: { wrap: true, width: 330 }, cell: (c) => {
      const { key, about } = c.row.original;
      if (isIndex(c.row.original)) return <span className="block py-1"><span className="font-medium text-fg">{c.getValue()}</span><span className="mt-0.5 block leading-snug text-fg-2">Index</span></span>;
      return (
        <span className="block py-1">
          <button type="button" aria-pressed={key === r.rules} className={cn("text-left font-medium", key === r.rules ? "text-fg" : "text-cta")}>{c.getValue()}</button>
          <span className="mt-0.5 block leading-snug text-fg-2">{key === r.live ? "What your live calls follow." : about}</span>
        </span>
      );
    } }),
    gain("net_profit", "Profit"), gain("return_pct", "Return"), gain("first_half_pct", halves[0]), gain("second_half_pct", halves[1]), gain("xirr_pct", "XIRR"),
    rc.accessor("max_drawdown_pct", { header: "Largest fall", meta: { numeric: true }, cell: (c) => (c.getValue() == null ? "–" : pc(c.getValue()!)) }),
    rc.accessor("trades", { header: "Trades", meta: { numeric: true }, cell: (c) => (isIndex(c.row.original) ? "–" : c.getValue()) }),
    rc.accessor("win_rate_pct", { header: "Win rate", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    rc.accessor("open_profit", { header: "Still open", meta: { numeric: true }, cell: (c) => (isIndex(c.row.original) ? "–" : inr(c.getValue(), true)) }),
  ];
  return (
    <>
      <DataTable className="min-w-[1120px]" data={[...r.compare, ...r.indexes]} columns={cols} rowKey={(x) => x.key} selectedKey={r.rules} onRowClick={(x) => { if (!isIndex(x)) onRules(x.key); }} empty="The setups are still being worked out for each stock." />
      <p className="max-w-[95ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Still open: the part of the profit in trades not sold yet. Indexes: bought on the first day and held, without dividends or costs. Pick a setup to see its full result. Your live calls don&apos;t change.
      </p>
    </>
  );
}

function Months({ r }: { r: TestResult }) {
  const max = Math.max(1, ...r.months.map((m) => Math.abs(m.pnl)));
  return (
    <ul className="px-4 py-2 text-[12px]">
      {r.months.map((m) => (
        <li key={m.month} className="grid grid-cols-[52px_minmax(0,1fr)_84px_60px] items-center gap-3 py-1">
          <span className="text-fg-2">{new Date(`${m.month}-01`).toLocaleDateString("en-IN", { month: "short", year: "2-digit" })}</span>
          {/* losses to the left of the centre line, gains to the right */}
          <span aria-hidden className="relative h-1.5">
            <span className="absolute inset-y-[-3px] left-1/2 w-px bg-hairline-strong" />
            <span className={cn("absolute inset-y-0 rounded-full", m.pnl >= 0 ? "left-1/2 bg-bull-mark" : "right-1/2 bg-bear-mark")} style={{ width: `${(Math.abs(m.pnl) / max) * 50}%` }} />
          </span>
          <span className={cn("num text-right", toneOf(Math.round(m.pnl)) ?? "text-fg-3")}>{inr(m.pnl, true)}</span>
          <span className="num text-right text-fg-2">{pc(m.pct)}</span>
        </li>
      ))}
    </ul>
  );
}

const REASON: Record<ExitReason, string> = {
  stop: "Stop-loss", breakeven: "Stop at buy price", trail: "Trailed stop", target: "Final target", choch: "Trend turned", average: "Closed under its average", rank: "Dropped in the ranking", cash: "Moved to cash", weak: "Weaker than market and sector", open: "Still open",
};
const rc = columnHelper<TestRuleRow>();
const cc = columnHelper<TestTrade>();
const columns = [
  cc.accessor("opened", { header: "Bought", cell: (c) => <span className="num">{day(c.getValue())}</span> }),
  cc.accessor("symbol", { header: "Stock", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
  cc.accessor("shares", { header: "Shares", meta: { numeric: true } }),
  cc.accessor("entry", { header: "Buy", meta: { numeric: true }, cell: (c) => px(c.getValue()) }),
  cc.accessor("exit", { header: "Sell", meta: { numeric: true }, cell: (c) => px(c.getValue()) }),
  cc.accessor("closed", { header: "Sold", cell: (c) => <span className="num">{c.getValue() ? day(c.getValue()!) : "–"}</span> }),
  cc.accessor("reason", { header: "Exit", cell: (c) => REASON[c.getValue()] }),
  cc.accessor("charges", { header: "Charges", meta: { numeric: true }, cell: (c) => px(c.getValue()) }),
  cc.accessor("net", { header: "Profit", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{inr(c.getValue(), true)}</span> }),
  cc.accessor("result_r", { header: "R", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{rr(c.getValue())}</span> }),
];
