// Test: replay the strategy's calls over a past period (backend app/backtest). Pick the time, the stocks and the starting
// amount; the result shows profit after charges, CAGR, drawdown, the trades and where setups stopped. The money here
// is made up by the tester, so it is not covered by Hide amounts.
import { useEffect, useRef, useState } from "react";
import { ColorType, CrosshairMode, LineSeries, createChart, type Time } from "lightweight-charts";
import { TriangleAlert } from "lucide-react";
import DataTable, { columnHelper } from "@/components/DataTable";
import { chartColors } from "@/components/chartTheme";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { SutraLoader } from "../brand/SutraMark";
import { useTheme } from "../theme";
import type { ExitReason, TestBottom, TestDip, TestDipKind, TestExit, TestHold, TestLab, TestLoss, TestLuck, TestMoney, TestRally, TestRallies, TestResult, TestRuleRow, TestSign, TestTrade, TestTradeSign } from "../types";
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
const share = (n: number, of: number) => (of ? (n / of) * 100 : null);
const day = (s: string) => new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
const toneOf = (n: number | null | undefined) => (n == null || n === 0 ? undefined : n > 0 ? "text-bull" : "text-bear");

// Two years are compared year by year, a shorter period by its halves.
type Halves = [string, string];
const halvesOf = (r: TestResult): Halves => (r.days > 500 ? ["1st year", "2nd year"] : ["1st half", "2nd half"]);

// The last test stays on screen when you leave the tab and come back.
let kept = { months: 12, universe: "nifty50", amount: "100000", result: null as TestResult | null, tested: { months: 12, universe: "nifty50", amount: 100_000 } };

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
  const run = async (e: React.FormEvent) => {
    e.preventDefault();
    if (amountError || busy) return;
    tested.current = { months, universe, amount: value };
    setBusy(true); setError("");
    try { setR(await api.backtest(months, universe, value)); }
    catch (x) { setR(null); setError(x instanceof Error ? x.message : String(x)); }
    finally { setBusy(false); }
  };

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
  return (
    <>
      <p className="mb-3 flex flex-wrap gap-x-4 gap-y-1 px-1 text-[12px] text-fg-2">
        <span className="text-fg">{label}, {r.stocks} stocks</span>
        <span className="num">{r.start && day(r.start)} to {r.end && day(r.end)}</span>
        <span className="num">{inr(r.amount)} start</span>
        <span><span className="num">{r.risk_pct}%</span> risk per trade</span>
        {r.compare.length > 0 && <span className="text-fg">{r.rules_label}</span>}
      </p>
      {r.warnings.length > 0 && (
        <div role="status" className="mb-4 flex gap-2.5 rounded-sm bg-warn-tint px-3 py-2.5 text-[13px] leading-snug text-warn">
          <TriangleAlert size={15} strokeWidth={1.5} className="mt-0.5 shrink-0" />
          <div className="flex flex-col gap-1">{r.warnings.map((w) => <p key={w}>{w}</p>)}</div>
        </div>
      )}

      <section aria-label="Result" className="mb-4 grid grid-cols-2 rounded-sm border border-hairline bg-panel min-[700px]:grid-cols-3 min-[1600px]:grid-cols-6">
        <Metric label="Profit after charges" value={inr(r.net_profit, true)} tone={r.net_profit} info={`${inr(r.amount)} became ${inr(r.end_value)}, a return of ${pc(r.return_pct)}. Trades still open count at their last close.`} />
        <Metric label="CAGR" value={r.cagr_pct == null ? "–" : pc(r.cagr_pct)} tone={r.cagr_pct} info={r.cagr_pct == null ? "Needs at least 90 days." : "Yearly growth rate of the account, after charges."} />
        <Metric label="Max drawdown" value={r.max_drawdown_pct == null ? "–" : pc(r.max_drawdown_pct)} tone={r.max_drawdown_pct ? -1 : undefined} info={`Largest fall from a peak: ${inr(r.max_drawdown_rs)}, on daily closing values.${r.fall?.nifty_pct != null ? ` From ${day(r.fall.start)} to ${day(r.fall.end)}, while the Nifty 50 moved ${pc(r.fall.nifty_pct)}.` : ""}`} />
        <Metric label="Trades" value={String(r.trades)} info={r.open_trades ? `${closed} closed, ${r.open_trades} still open.` : "Every trade is closed."} />
        <Metric label="Win rate" value={r.win_rate_pct == null ? "–" : `${r.win_rate_pct.toFixed(1)}%`} info={closed ? `${r.wins} won, ${r.losses} lost, after charges.` : "No closed trades yet."} />
        <Metric label="Charges" value={inr(r.charges_total)} info="All Zerodha delivery charges, already taken out of the profit." />
      </section>

      <div className="mb-4">
        <Panel title="Compare rules">
          {r.updating && <p role="status" className="border-b border-hairline px-3 py-2 text-[12px] text-warn">{r.updating}</p>}
          {r.compare.length > 0 ? <Compare r={r} onRules={onRules} /> : <Empty h={72}>The other rules and the missed rallies are still being worked out for each stock.</Empty>}
        </Panel>
      </div>
      {r.lab && <div className="mb-4"><Panel title="Best combinations"><Combos x={r.lab} r={r} onRules={onRules} /></Panel></div>}
      {r.lab && r.lab.checks.length > 0 && <div className="mb-4"><Panel title="What each check adds"><Checks x={r.lab} picked={r.rules} onRules={onRules} /></Panel></div>}
      {r.lab && r.lab.early.length > 0 && <div className="mb-4"><Panel title="Getting into a rise earlier"><Early x={r.lab} total={r.rallies?.total ?? 0} picked={r.rules} onRules={onRules} /></Panel></div>}
      {r.lab && r.lab.prints.length > 0 && <div className="mb-4"><Panel title="Before the rise: signs of large buyers"><Prints x={r.lab} halves={halvesOf(r)} /></Panel></div>}
      {r.lab && r.lab.money.length > 0 && <div className="mb-4"><Panel title="With more or less money"><Money x={r.lab} picked={r.rules} onRules={onRules} /></Panel></div>}
      {r.lab && r.lab.stay_exits.length > 0 && <div className="mb-4"><Panel title="A held stock falls: stay or get out"><Stay x={r.lab} halves={halvesOf(r)} picked={r.rules} onRules={onRules} /></Panel></div>}
      {r.lab && r.lab.losses.length > 0 && <div className="mb-4"><Panel title="Where the losing trades went wrong"><Losses x={r.lab} picked={r.rules} onRules={onRules} /></Panel></div>}
      {r.lab && r.lab.luck.length > 0 && <div className="mb-4"><Panel title="How much of it was luck"><Luck x={r.lab} picked={r.rules} onRules={onRules} /></Panel></div>}
      {r.lab && r.lab.bottoms.length > 0 && <div className="mb-4"><Panel title="Which signs find the bottom of a fallen stock"><Bottoms x={r.lab} halves={halvesOf(r)} /></Panel></div>}
      {r.lab && r.lab.dips.length > 0 && <div className="mb-4"><Panel title="How many dips before a fallen stock turned"><Dips x={r.lab} halves={halvesOf(r)} /></Panel></div>}
      {r.lab && <Common x={r.lab} halves={halvesOf(r)} />}
      {r.rallies && <RallyPanels x={r.rallies} />}

      <div className="mb-4 grid gap-4 min-[1180px]:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel title="Account value"><ValueChart r={r} /></Panel>
        <Panel title="Charges"><ChargeList r={r} /></Panel>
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
              <KV k="Money in stocks, average" v={`${r.exposure_pct.toFixed(1)}%`} />
              <KV k="Return" v={pc(r.return_pct)} tone={toneOf(r.return_pct)} />
              <KV k="Nifty 50 return" v={r.nifty_return_pct == null ? "–" : pc(r.nifty_return_pct)} tone={toneOf(r.nifty_return_pct)} />
            </dl>
          </Panel>
          <div className="min-w-0 min-[700px]:max-[1179px]:col-span-2"><Panel title="Drawdown"><ZeroChart points={r.curve.map((x) => ({ date: x.date, v: x.drawdown }))} unit="%" label="Below the peak" /></Panel></div>
        </div>
      )}

      <div className="mb-4 grid gap-4 min-[1180px]:grid-cols-2">
        <Panel title="Calls"><Calls r={r} /></Panel>
        <Panel title="Month by month"><Months r={r} /></Panel>
      </div>
      {r.common.length > 0 && <div className="mb-4"><Panel title="What winning and losing trades had in common"><TradeSigns r={r} /></Panel></div>}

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

function ValueChart({ r }: { r: TestResult }) {
  const [theme] = useTheme();
  const box = useRef<HTMLDivElement>(null);
  const last = r.curve[r.curve.length - 1];
  const [hover, setHover] = useState<TestResult["curve"][number] | null>(null);
  useEffect(() => {
    const k = chartColors();
    const c = createChart(box.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: k.muted, fontFamily: k.font, fontSize: 11, attributionLogo: true },
      grid: { vertLines: { visible: false }, horzLines: { color: k.grid } },
      rightPriceScale: { borderColor: k.border }, timeScale: { borderColor: k.border },
      crosshair: { mode: CrosshairMode.Magnet }, handleScroll: false, handleScale: false,
      localization: { priceFormatter: (p: number) => Math.round(p).toLocaleString("en-IN") },
    });
    const line = (color: string) => c.addSeries(LineSeries, { color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 4 });
    line(k.muted).setData(r.curve.filter((x) => x.nifty != null).map((x) => ({ time: x.date as Time, value: x.nifty! })));
    line(k.accent).setData(r.curve.map((x) => ({ time: x.date as Time, value: x.value })));
    c.timeScale().fitContent();
    const by = new Map(r.curve.map((x) => [x.date, x]));
    c.subscribeCrosshairMove((e) => setHover((e.time && by.get(String(e.time))) || null));
    return () => c.remove();
  }, [r, theme]);
  const at = hover ?? last;
  const key = (swatch: string, label: string, v: number | null) => (
    <span className="flex items-center gap-1.5">
      <span aria-hidden className={cn("h-0.5 w-3 rounded-full", swatch)} />
      <span className="text-fg-2">{label}</span><span className="num text-fg">{v == null ? "–" : inr(v)}</span>
    </span>
  );
  return (
    <div className="p-3">
      <div className="mb-2 flex flex-wrap items-center gap-x-5 gap-y-1 text-[12px]">
        {key("bg-cta", "Strategy", at.value)}
        {key("bg-fg-3", "Same money in Nifty 50", at.nifty)}
        <span className="num ml-auto text-[11px] text-fg-3">{day(at.date)}</span>
      </div>
      <div ref={box} className="h-[240px]" role="img" aria-label={`Account value ${inr(last.value)} at the end, Nifty 50 ${last.nifty == null ? "not known" : inr(last.nifty)}`} />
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

function Bars({ rows }: { rows: { label: string; count: number }[] }) {
  const max = Math.max(1, ...rows.map((s) => s.count));
  return (
    <ul className="mt-1.5">
      {rows.map((s) => (
        <li key={s.label} className="grid grid-cols-[minmax(0,1fr)_minmax(60px,34%)_32px] items-center gap-3 py-1">
          <span className="text-fg">{s.label}</span>
          <span aria-hidden className="h-1.5 rounded-full bg-elevated"><span className="block h-full rounded-full bg-fg-3" style={{ width: `${(s.count / max) * 100}%` }} /></span>
          <span className="num text-right text-fg">{s.count}</span>
        </li>
      ))}
    </ul>
  );
}

// One row per rule set or combination, with the maths that decides whether it can make money: the win rate it had against
// the win rate its average win and loss need. Picking one shows its full result; live calls don't change.
function RuleTable({ rows, header, total, halves, picked, onRules, fullRisk, empty }: { rows: TestRuleRow[]; header: string; total: number; halves: Halves; picked: string; onRules: (rules: string) => void; fullRisk?: boolean; empty?: string }) {
  const half = (key: "first_half_pct" | "second_half_pct", name: string) =>
    rc.accessor(key, { header: name, meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> });
  const cols = [
    rc.accessor("label", { header, enableSorting: false, meta: { wrap: true, width: 270 }, cell: (c) => (
      <span className="block py-1">
        <button type="button" aria-pressed={c.row.original.key === picked} className={cn("text-left font-medium", c.row.original.key === picked ? "text-fg" : "text-cta")}>{c.getValue()}</button>
        <span className="mt-0.5 block leading-snug text-fg-2">{c.row.original.about}</span>
      </span>
    ) }),
    rc.accessor("calls", { header: "Calls", meta: { numeric: true } }),
    rc.accessor("no_money", { header: "No money", meta: { numeric: true } }),
    rc.accessor("trades", { header: "Trades", meta: { numeric: true } }),
    rc.accessor("rallies_bought", { header: "Rises caught", meta: { numeric: true }, cell: (c) => whole(share(c.getValue(), total)) }),
    rc.accessor("late_pct", { header: "Already risen", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    rc.accessor("rallies_traded", { header: "Bought", meta: { numeric: true }, cell: (c) => whole(share(c.getValue(), total)) }),
    rc.accessor("win_rate_pct", { header: "Win rate", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    rc.accessor("needed_win_pct", { header: "Needs", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    rc.accessor("avg_win", { header: "Win / loss", enableSorting: false, meta: { numeric: true }, cell: (c) => {
      const x = c.row.original;
      return `${x.avg_win == null ? "–" : inr(x.avg_win, true)} / ${x.avg_loss == null ? "–" : inr(x.avg_loss, true)}`;
    } }),
    rc.accessor("net_profit", { header: "Profit", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{inr(c.getValue(), true)}</span> }),
    rc.accessor("open_profit", { header: "Still open", meta: { numeric: true }, cell: (c) => inr(c.getValue(), true) }),
    half("first_half_pct", halves[0]), half("second_half_pct", halves[1]),
    rc.accessor("max_drawdown_pct", { header: "Drawdown", meta: { numeric: true }, cell: (c) => (c.getValue() == null ? "–" : pc(c.getValue()!)) }),
    ...(fullRisk ? [rc.accessor("full_risk_pct", { header: "Full risk", meta: { numeric: true }, cell: (c) => (c.getValue() == null ? "–" : <span className={toneOf(c.getValue())}>{pc(c.getValue()!)}</span>) })] : []),
  ];
  return <DataTable className="min-w-[1560px]" data={rows} columns={cols} rowKey={(x) => x.key} selectedKey={picked} onRowClick={(x) => onRules(x.key)} empty={empty} />;
}

function Compare({ r, onRules }: { r: TestResult; onRules: (rules: string) => void }) {
  return (
    <>
      <RuleTable rows={r.compare} header="Rules" total={r.rallies?.total ?? 0} halves={halvesOf(r)} picked={r.rules} onRules={onRules} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        No money: calls that came while all your money was in other stocks. Rises caught: a buy order would have filled during the rise. Already risen: how much of the rise was over at that buy. Bought: with your money and limits. Needs: the win rate at which the average win pays for the average loss, on closed trades. Still open: the part of the profit in trades not sold yet.
        Pick a row to see its full result. This never changes your live calls: the Rules tab shows what they follow.
      </p>
    </>
  );
}

// lab.py, worked out by the evening job: every way to buy x way to sell x market, best weaker half first.
function Combos({ x, r, onRules }: { x: TestLab; r: TestResult; onRules: (rules: string) => void }) {
  const total = r.rallies?.total ?? 0;
  const halves = halvesOf(r);
  const [view, setView] = useState<"ideas" | "best">("ideas");
  const line = (title: string, row: TestRuleRow | null, text: (row: TestRuleRow) => React.ReactNode, none: string) => (
    <li className="px-4 py-2.5">
      <span className="block text-fg-2">{title}</span>
      {row ? <><button type="button" onClick={() => onRules(row.key)} className="mt-0.5 text-left font-medium text-cta">{row.label}</button><span className="mt-0.5 block text-fg">{text(row)}</span></>
        : <span className="mt-0.5 block text-fg">{none}</span>}
    </li>
  );
  const gain = (n: number) => <span className={cn("num", toneOf(n))}>{pc(n)}</span>;
  return (
    <>
      <ul className="grid border-b border-hairline text-[12px] leading-snug max-[699px]:divide-y min-[700px]:grid-cols-3 min-[700px]:divide-x divide-hairline">
        <li className="px-4 py-2.5">
          <span className="block text-fg-2">Made money in both {r.days > 500 ? "years" : "halves"}, 30 trades or more</span>
          <span className="mt-0.5 block font-medium text-fg"><span className="num">{x.passed}</span> of <span className="num">{x.tried}</span> combinations</span>
        </li>
        {line("Of those, caught the most rises", x.widest, (w) => <><span className="num">{whole(share(w.rallies_bought, total))}</span> caught, profit {gain(w.return_pct)}</>, "None passed.")}
        {line(`Best of the ${halves[0]}, then left alone`, x.picked, (w) => <>{gain(w.first_half_pct)} in the {halves[0]}, {gain(w.second_half_pct)} in the 2nd</>, `Too few trades in the ${halves[0]}.`)}
      </ul>
      <div className="flex px-4 py-3"><Choice label="Show" value={view} options={[["ideas", "Each idea at its best"], ["best", `Best ${x.combos.length}`]]} onChange={setView} /></div>
      <div className="border-t border-hairline">
        <RuleTable key={view} rows={view === "ideas" ? x.ideas : x.combos} header="Setup" total={total} halves={halves} picked={r.rules} onRules={onRules} fullRisk={view === "ideas"} />
      </div>
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Every row starts with {inr(x.amount)} and is ranked by its weaker {r.days > 500 ? "year" : "half"}. With {x.tried} tries some look good by luck: trust the best ones only if the one picked on the {halves[0]} also made money in the 2nd.
        {view === "ideas" && <> Full risk: the return if the risk is not halved after 2 losses in a row, as your risk rules do now.</>}
        Stocks that left the index or were delisted are missing, which flatters the fallen stock setups most.
      </p>
    </>
  );
}

function SignTable({ rows, header, any, halves }: { rows: TestSign[]; header: string; any: number | null; halves: Halves }) {
  const cols = [
    sc.accessor("label", { header, enableSorting: false, meta: { wrap: true, width: 330 }, cell: (c) => <span className="text-fg">{c.getValue()}</span> }),
    sc.accessor("rallies_pct", { header: "Rises with it", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    sc.accessor("all_pct", { header: "Any evening", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    sc.accessor("up_pct", { header: "Rose 20% next", meta: { numeric: true }, cell: (c) => <span className={any != null && c.getValue() != null ? toneOf(Math.round(c.getValue()!) - Math.round(any)) : undefined}>{whole(c.getValue())}</span> }),
    sc.accessor("first_half_pct", { header: halves[0], meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    sc.accessor("second_half_pct", { header: halves[1], meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
  ];
  return <DataTable className="min-w-[720px]" data={rows} columns={cols} rowKey={(x) => x.label} />;
}

// lab.py: the same buy and the same way to sell, with one market check or cash rule at a time.
interface CheckRow { buy: string; label: string; cells: Record<string, TestRuleRow> }
const CHECKS: [string, string][] = [["all", "No check"], ["nifty50", "Nifty rising"], ["breadth", "Most stocks rising"], ["sector", "Sector rising"], ["checks", "All three"]];
const CASH: [string, string][] = [["rank", "Never in cash"], ["cash200", "Nifty under its 200-day average"], ["cash50", "Most stocks under their 50-day average"]];
function Checks({ x, picked, onRules }: { x: TestLab; picked: string; onRules: (rules: string) => void }) {
  const rows = (of: (buy: string, exit: string, market: string) => string | null): CheckRow[] => {
    const out = new Map<string, CheckRow>();
    for (const r of x.checks) {
      const [buy, exit, market] = r.key.split(".");
      const cell = of(buy, exit, market);
      if (!cell) continue;
      const row = out.get(buy) ?? { buy, label: r.label.split(",").slice(0, buy.startsWith("mom") ? 2 : 1).join(","), cells: {} };
      row.cells[cell] = r;
      out.set(buy, row);
    }
    return [...out.values()];
  };
  const table = (header: string, data: CheckRow[], names: [string, string][]) => (
    <DataTable className="min-w-[860px]" data={data} rowKey={(c) => c.buy} columns={[
      kc.accessor("label", { header, enableSorting: false, meta: { wrap: true, width: 190 }, cell: (c) => <span className="text-fg">{c.getValue()}</span> }),
      ...names.map(([key, name]) => kc.display({ id: key, header: name, meta: { numeric: true }, cell: (c) => {
        const r = c.row.original.cells[key];
        return !r ? "–" : (
          <button type="button" aria-pressed={r.key === picked} onClick={() => onRules(r.key)} className={cn("whitespace-nowrap rounded-sm px-1 py-1 text-right hover:bg-elevated", r.key === picked && "bg-cta-tint")}>
            <span className={cn("block font-medium", toneOf(r.return_pct))}>{pc(r.return_pct)}</span>
            <span className="mt-0.5 block text-fg-2">{r.trades} of {r.calls} calls</span>
            <span className="block text-fg-2">fell {r.max_drawdown_pct == null ? "–" : pc(r.max_drawdown_pct)}</span>
          </button>
        );
      } })),
    ]} />
  );
  return (
    <>
      {table("Setup", rows((_, exit, market) => (["avg50", "rank"].includes(exit) ? market : null)), CHECKS)}
      <div className="border-t border-hairline">{table("Move to cash", rows((buy, exit, market) => (buy.startsWith("mom") && market === "all" ? exit : null)), CASH)}</div>
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Each cell: the return, the calls bought out of all calls, and the largest fall from a peak. Breakouts and new highs are sold under the 50-day average, momentum below 20th place.
        Sector rising: above its 50-day average and stronger than half of the sectors. The cash rules are checked once a week: everything is sold, and the ranking is bought again when the market recovers.
      </p>
    </>
  );
}

// lab.py: how much of a rise was over at the buy, against what buying sooner costs in false starts.
const SPEEDS: [string, string][] = [["all", "No market check"], ["nifty20", "Nifty above its 20-day average"], ["breadth", "Most stocks rising"]];
function Early({ x, total, picked, onRules }: { x: TestLab; total: number; picked: string; onRules: (rules: string) => void }) {
  const rows = [...new Set(x.early.map((r) => r.key.split(".")[0]))].map((buy): CheckRow => {
    const mine = x.early.filter((r) => r.key.startsWith(`${buy}.`));
    return { buy, label: buy === "wide" ? "20-day high" : mine[0].label.split(",")[0], cells: Object.fromEntries(mine.map((r) => [r.key.split(".")[2], r])) };
  });
  return (
    <>
      <DataTable className="min-w-[860px]" data={rows} rowKey={(c) => c.buy} columns={[
        kc.accessor("label", { header: "Buy", enableSorting: false, meta: { wrap: true, width: 190 }, cell: (c) => <span className="text-fg">{c.getValue()}</span> }),
        ...SPEEDS.map(([key, name]) => kc.display({ id: key, header: name, meta: { numeric: true }, cell: (c) => {
          const r = c.row.original.cells[key];
          return !r ? "–" : (
            <button type="button" aria-pressed={r.key === picked} onClick={() => onRules(r.key)} className={cn("whitespace-nowrap rounded-sm px-1 py-1 text-right hover:bg-elevated", r.key === picked && "bg-cta-tint")}>
              <span className="block font-medium text-fg">{whole(r.late_pct)} of the rise over</span>
              <span className={cn("mt-0.5 block", toneOf(r.return_pct))}>{pc(r.return_pct)}</span>
              <span className="block text-fg-2">wins {whole(r.win_rate_pct)}, needs {whole(r.needed_win_pct)}</span>
              <span className="block text-fg-2">{whole(share(r.rallies_bought, total))} of rises caught</span>
            </button>
          );
        } })),
      ]} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Each cell: how much of the rise was over at the first buy signal, the return with {inr(x.amount)}, the win rate against the one it needs to break even, and the share of the rises of 20% or more with a buy signal.
        All are sold at the stop-loss or after a close under the 50-day average, so only the buy differs.
      </p>
    </>
  );
}

// footprints.py: what could be seen while the stock was still quiet. The pairs and triples are picked on the first half only.
function Prints({ x, halves }: { x: TestLab; halves: Halves }) {
  return (
    <>
      <SignTable rows={x.prints} header="Sign" any={x.prints_up_pct} halves={halves} />
      {x.print_groups.length > 0 && <div className="border-t border-hairline"><SignTable rows={x.print_groups} header="Signs together" any={x.prints_up_pct} halves={halves} /></div>}
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Only evenings on which the stock closed at most 8% above its 20-day low. Rises with it: share of such evenings just before a big rise that showed the sign.
        Rose 20% next: of all such evenings with the sign, how often the stock then rose 20% before it fell 10%; on any quiet evening that was {whole(x.prints_up_pct)}.
        The signs together are the best of the first half, so the second half is their real test.
      </p>
    </>
  );
}

// lab.py: is the result the same with another amount, and what does money added only in a bullish market earn.
function Money({ x, picked, onRules }: { x: TestLab; picked: string; onRules: (rules: string) => void }) {
  const cols = [
    mc.accessor("label", { header: "Setup", enableSorting: false, meta: { wrap: true, width: 230 }, cell: (c) => (
      <button type="button" aria-pressed={c.row.original.key === picked} className={cn("py-1 text-left font-medium", c.row.original.key === picked ? "text-fg" : "text-cta")}>{c.getValue()}</button>
    ) }),
    ...x.amounts.map((a, i) => mc.accessor((r) => r.returns[i], { id: `amount-${a}`, header: inr(a), meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> })),
    mc.accessor("base_year_pct", { header: "Base, a year", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> }),
    mc.accessor("in_pct", { header: "Extra money in", meta: { numeric: true }, cell: (c) => `${whole(c.getValue())} of days` }),
    mc.accessor("extra_profit", { header: "Extra profit", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{inr(c.getValue(), true)}</span> }),
    mc.accessor("extra_year_pct", { header: "Extra, a year", meta: { numeric: true }, cell: (c) => (c.getValue() == null ? "–" : <span className={toneOf(c.getValue())}>{pc(c.getValue()!)}</span>) }),
    mc.accessor("drawdown_pct", { header: "Drawdown", meta: { numeric: true }, cell: (c) => (c.getValue() == null ? "–" : pc(c.getValue()!)) }),
  ];
  return (
    <>
      <DataTable className="min-w-[1080px]" data={x.money} columns={cols} rowKey={(r) => r.key} selectedKey={picked} onRowClick={(r) => onRules(r.key)} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        First the return when you start with each amount. Then {inr(x.amount)} as the base, and {inr(x.extra)} more only while the Nifty 50 is above its 50 and 200-day averages and most stocks are above their 50-day average, checked once a week.
        It comes out again as cash gets free. Added money is never counted as profit. Adding makes sense only when the extra money earns more a year than the base.
      </p>
    </>
  );
}

// stay.py: what followed when a rising stock fell under its average, then the same buys with different ways to sell.
const some = (v: number | null, show: (v: number) => string) => (v == null ? "–" : show(v));
function Stay({ x, halves, picked, onRules }: { x: TestLab; halves: Halves; picked: string; onRules: (rules: string) => void }) {
  const dips = [
    kd.accessor("label", { header: "Over the last 20 sessions", enableSorting: false, meta: { wrap: true, width: 270 }, cell: (c) => (
      <><span className="block text-fg">{c.getValue()}</span><span className="block text-fg-2">Nifty {c.row.original.market_up ? "above" : "under"} its 50-day average</span></>
    ) }),
    kd.accessor("cases", { header: "Cases", meta: { numeric: true } }),
    kd.accessor("back_pct", { header: "Recovered", meta: { numeric: true }, cell: (c) => some(c.getValue(), whole) }),
    kd.accessor("fell_pct", { header: "Fell more", meta: { numeric: true }, cell: (c) => some(c.getValue(), whole) }),
    kd.accessor("higher_pct", { header: "Higher within 20", meta: { numeric: true }, cell: (c) => some(c.getValue(), whole) }),
    kd.accessor("after_pct", { header: "After 60", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue() ?? 0)}>{some(c.getValue(), pc)}</span> }),
    kd.accessor("low_pct", { header: "Lowest point", meta: { numeric: true }, cell: (c) => some(c.getValue(), pc) }),
    kd.accessor("first_half_pct", { header: halves[0], meta: { numeric: true }, cell: (c) => some(c.getValue(), whole) }),
    kd.accessor("second_half_pct", { header: halves[1], meta: { numeric: true }, cell: (c) => some(c.getValue(), whole) }),
  ];
  const moved = (v: number | null) => <span className={toneOf(v)}>{some(v, pc)}</span>;
  const holds = [
    kh.accessor("label", { header: "Each breakout buy on its own", enableSorting: false, meta: { wrap: true, width: 270 }, cell: (c) => <span className="text-fg">{c.getValue()}</span> }),
    kh.accessor("average_pct", { header: "Average", meta: { numeric: true }, cell: (c) => moved(c.getValue()) }),
    kh.accessor("middle_pct", { header: "Middle", meta: { numeric: true }, cell: (c) => moved(c.getValue()) }),
    kh.accessor("first_half_pct", { header: halves[0], meta: { numeric: true }, cell: (c) => moved(c.getValue()) }),
    kh.accessor("second_half_pct", { header: halves[1], meta: { numeric: true }, cell: (c) => moved(c.getValue()) }),
    kh.accessor("won_pct", { header: "Won", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    kh.accessor("worst_pct", { header: "Worst tenth under", meta: { numeric: true }, cell: (c) => pc(c.getValue()) }),
    kh.accessor("days", { header: "Days held", meta: { numeric: true } }),
    kh.accessor("buys", { header: "Buys", meta: { numeric: true } }),
    kh.accessor("open", { header: "Still open", meta: { numeric: true } }),
  ];
  const exits = [
    ke.accessor("sell", { header: "Way to sell", enableSorting: false, meta: { wrap: true, width: 270 }, cell: (c) => (
      <button type="button" aria-pressed={c.row.original.key === picked} className="py-1 text-left">
        <span className={cn("block font-medium first-letter:uppercase", c.row.original.key === picked ? "text-fg" : "text-cta")}>{c.getValue()}</span>
        <span className="block text-fg-2">{c.row.original.buy}</span>
      </button>
    ) }),
    ke.accessor("return_pct", { header: "Return", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> }),
    ke.accessor("first_half_pct", { header: halves[0], meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> }),
    ke.accessor("second_half_pct", { header: halves[1], meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> }),
    ke.accessor((r) => r.fall?.pct ?? 0, { id: "fall", header: "Largest fall", meta: { numeric: true }, cell: (c) => pc(c.getValue()) }),
    ke.accessor((r) => r.fall?.nifty_pct ?? null, { id: "nifty", header: "Nifty then", meta: { numeric: true }, cell: (c) => some(c.getValue(), pc) }),
    ke.accessor("trades", { header: "Trades", meta: { numeric: true } }),
    ke.accessor("cost", { header: "Costs", meta: { numeric: true }, cell: (c) => inr(c.getValue()) }),
    ke.accessor("back_pct", { header: "Recovered", meta: { numeric: true }, cell: (c) => some(c.getValue(), whole) }),
    ke.accessor("fell_pct", { header: "Fell more", meta: { numeric: true }, cell: (c) => some(c.getValue(), whole) }),
    ke.accessor("stayed", { header: "Staying", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{inr(c.getValue(), true)}</span> }),
  ];
  return (
    <>
      <DataTable className="min-w-[980px]" data={x.stay_dips} columns={dips} rowKey={(r) => `${r.label}${r.market_up}`} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Every time a stock closed under its 50-day average after 10 sessions or more above it, from the next open. Recovered or fell: which 10% move came first within 60 sessions. Higher within 20: it closed above that open again within 20 sessions, so buying back would have cost more.
        The two halves are of Recovered. Selling and buying back costs about {x.swap_pct.toFixed(2)}% of the money in the stock.
      </p>
      <div className="border-t border-hairline">
        <DataTable className="min-w-[1080px]" data={x.stay_exits} columns={exits} rowKey={(r) => r.key} selectedKey={picked} onRowClick={(r) => onRules(r.key)} />
      </div>
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Nifty then: what the Nifty 50 did over the days of the largest fall. Costs: all charges and 0.1% slippage each way. Recovered and fell are counted from each sale price.
        Staying: what the sold shares would have gained or lost over the next 60 sessions, so a loss means that selling was right.
      </p>
      {x.stay_holds.length > 0 && (
        <>
          <div className="border-t border-hairline"><DataTable className="min-w-[980px]" data={x.stay_holds} columns={holds} rowKey={(r) => r.key} /></div>
          <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
            Is a close under the 50-day average a warning to act on? The same buys, each with the same money and the 25% stop-loss of a multibagger, after costs. The 40-week break is two weekly closes in a row under the 40-week average.
            {x.early_better_pct != null && <> Of {x.early_breaks} buys that closed under the 50-day average, selling there beat waiting in {whole(x.early_better_pct)}.</>} Buys still open count at the last close.
          </p>
        </>
      )}
    </>
  );
}

// lab.py: too early, too late, or the wrong stock.
function Losses({ x, picked, onRules }: { x: TestLab; picked: string; onRules: (rules: string) => void }) {
  const cols = [
    xc.accessor("label", { header: "Setup", enableSorting: false, meta: { wrap: true, width: 270 }, cell: (c) => (
      <button type="button" aria-pressed={c.row.original.key === picked} className={cn("py-1 text-left font-medium", c.row.original.key === picked ? "text-fg" : "text-cta")}>{c.getValue()}</button>
    ) }),
    xc.accessor("losers", { header: "Losing trades", meta: { numeric: true } }),
    xc.accessor("was_up_pct", { header: "Sold too late", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    xc.accessor("rose_later_pct", { header: "Bought too early", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    xc.accessor("fell_pct", { header: "Wrong stock", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    xc.accessor("stop_pct", { header: "Stop below buy", meta: { numeric: true }, cell: (c) => `${c.getValue().toFixed(1)}%` }),
    xc.accessor("lost_pct", { header: "Average loss", meta: { numeric: true }, cell: (c) => `${c.getValue().toFixed(1)}%` }),
  ];
  return (
    <>
      <DataTable className="min-w-[860px]" data={x.losses} columns={cols} rowKey={(r) => r.key} selectedKey={picked} onRowClick={(r) => onRules(r.key)} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Sold too late: the trade was up by as much as it risked, then turned into a loss. Bought too early: it never got that far, but the stock rose 10% above the buy within 60 sessions of the sale. Wrong stock: neither happened.
      </p>
    </>
  );
}

// lab.py: there are far more calls than money, so the same setup is replayed with other picks from the same calls.
function Luck({ x, picked, onRules }: { x: TestLab; picked: string; onRules: (rules: string) => void }) {
  const range = (key: "order" | "missed", name: string) => [
    lc.accessor((r) => r[key].low, { id: `${key}-range`, header: name, enableSorting: false, meta: { numeric: true }, cell: (c) => {
      const s = c.row.original[key];
      return <><span className={toneOf(s.low)}>{pc(s.low)}</span> to <span className={toneOf(s.high)}>{pc(s.high)}</span></>;
    } }),
    lc.accessor((r) => r[key].middle, { id: `${key}-middle`, header: "Middle", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> }),
    lc.accessor((r) => r[key].won_pct, { id: `${key}-won`, header: "Made money", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
  ];
  const cols = [
    lc.accessor("label", { header: "Setup", enableSorting: false, meta: { wrap: true, width: 250 }, cell: (c) => (
      <button type="button" aria-pressed={c.row.original.key === picked} className={cn("py-1 text-left font-medium", c.row.original.key === picked ? "text-fg" : "text-cta")}>{c.getValue()}</button>
    ) }),
    lc.accessor("return_pct", { header: "As tested", meta: { numeric: true }, cell: (c) => <span className={toneOf(c.getValue())}>{pc(c.getValue())}</span> }),
    ...range("order", "Random picks"), ...range("missed", "1 in 5 calls missed"),
  ];
  return (
    <>
      <DataTable className="min-w-[980px]" data={x.luck} columns={cols} rowKey={(r) => r.key} selectedKey={picked} onRowClick={(r) => onRules(r.key)} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        A setup gives far more calls than your money can buy. As tested, the stock that rose most over 3 months is bought first (for the old 7-step rules and fallen stocks: the best reward for its risk).
        Random picks: the same calls bought in a random order, 50 times. 1 in 5 calls missed: the usual order, with some calls left out at random, 50 times.
        The range leaves out the best and the worst tenth. Trust a setup when both ranges stay above zero.
      </p>
    </>
  );
}

// lab.py: the falling knife (the low didn't hold) against buying too late (the recovery was mostly over).
const BOTTOM: Record<string, [string, string]> = {
  bounce: ["Up 5% from the low", "No other sign, to compare with"], rsi: ["RSI recovers", "14-day RSI closes back above 30"],
  div: ["RSI divergence", "New low in price, not in RSI, then a turn up"], vp: ["Busy price level", "Turns up where much was traded in the last year"],
  vol: ["Volume sign", "Heavy selling that closes well off the low, or a jump on high volume"], two: ["Two signs", "Any two of the four within 5 days"], three: ["Three signs", "Any three of the four within 5 days"],
};
function Bottoms({ x, halves }: { x: TestLab; halves: Halves }) {
  const cols = [
    bc.accessor("key", { header: "Sign", enableSorting: false, meta: { wrap: true, width: 260 }, cell: (c) => (
      <span className="block py-1"><span className="font-medium text-fg">{BOTTOM[c.getValue()]?.[0]}</span><span className="mt-0.5 block leading-snug text-fg-2">{BOTTOM[c.getValue()]?.[1]}</span></span>
    ) }),
    bc.accessor("cases", { header: "Times", meta: { numeric: true } }),
    bc.accessor("above_pct", { header: "Bought above low", meta: { numeric: true }, cell: (c) => `${c.getValue().toFixed(1)}%` }),
    bc.accessor("held_pct", { header: "Low held", meta: { numeric: true }, cell: (c) => <span className={c.getValue() == null ? undefined : toneOf(c.getValue()! - c.row.original.needs_pct)}>{whole(c.getValue())}</span> }),
    bc.accessor("needs_pct", { header: "Needs", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    bc.accessor("first_half_pct", { header: halves[0], meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    bc.accessor("second_half_pct", { header: halves[1], meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    bc.accessor("timed_pct", { header: "Nifty turned up", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    bc.accessor("late_pct", { header: "Recovery over", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    bc.accessor("left_pct", { header: "Rise left", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
  ];
  return (
    <>
      <DataTable className="min-w-[1040px]" data={x.bottoms} columns={cols} rowKey={(b) => b.key} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Stocks 20% or more below their highest price in a year. Low held: rose 20% from the low before falling under it. Needs: how often that must happen to break even when you sell there. Nifty turned up: how often the low held when the Nifty 50 was above its 20-day average.
        Recovery over and rise left: for the lows that held, how much of the recovery was gone at the buy, and how much the stock still rose, within 120 sessions. Delisted stocks are missing, so the real chances are lower.
      </p>
    </>
  );
}

// lab.py: what waiting for one more dip costs, and what buying too early costs.
function Dips({ x, halves }: { x: TestLab; halves: Halves }) {
  const cols = [
    dc.accessor("dip", { header: "Dip", enableSorting: false, cell: (c) => <span className="text-fg">{c.getValue() === 1 ? "1st" : c.getValue() === 2 ? "2nd" : c.getValue() === 3 ? "3rd" : c.getValue() === 6 ? "6th or later" : `${c.getValue()}th`}</span> }),
    dc.accessor("cases", { header: "Times", meta: { numeric: true } }),
    dc.accessor("fallen_pct", { header: "Fallen by then", meta: { numeric: true }, cell: (c) => `−${whole(c.getValue())}` }),
    dc.accessor("turned_pct", { header: "Turned here", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    dc.accessor("first_half_pct", { header: halves[0], meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    dc.accessor("second_half_pct", { header: halves[1], meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    dc.accessor("share_pct", { header: "Of all turns", meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
  ];
  return (
    <>
      <DataTable className="min-w-[640px]" data={x.dips} columns={cols} rowKey={(d) => String(d.dip)} />
      <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
        Stocks 20% or more below their last high. Each lower low followed by a 5% bounce is one dip. Turned here: rose 20% from that dip before falling under it.
        {x.average_dips != null && <> The average turn came at dip <span className="num">{x.average_dips.toFixed(1)}</span>.</>} Stocks that were delisted or left the index are missing, so the real chances are lower.
      </p>
    </>
  );
}

function Common({ x, halves }: { x: TestLab; halves: Halves }) {
  return (
    <div className="mb-4 grid items-start gap-4 min-[1180px]:grid-cols-[minmax(0,3fr)_minmax(0,1fr)]">
      <Panel title="What the big rises had in common">
        <SignTable rows={x.signs} header="Sign" any={x.up_pct} halves={halves} />
        {x.groups.length > 0 && <div className="border-t border-hairline"><SignTable rows={x.groups} header="Signs together" any={x.up_pct} halves={halves} /></div>}
        <p className="max-w-[110ch] px-3 py-2.5 text-[12px] leading-relaxed text-fg-2">
          Rises with it: share of {x.rallies} rises that showed the sign on the first evening they closed 5% above their low. Rose 20% next: of all evenings with the sign, how often the stock then rose 20% before it fell 10%.
          On any evening that was {whole(x.up_pct)}, so a sign only helps when it is clearly higher in both halves.
        </p>
      </Panel>
      <Panel title="When the big rises began">
        <div className="px-4 py-2 text-[12px]"><Bars rows={x.started.map((m) => ({ label: new Date(`${m.label}-01`).toLocaleDateString("en-IN", { month: "short", year: "2-digit" }), count: m.count }))} /></div>
      </Panel>
    </div>
  );
}

// The signs on the evening before the buy, winners against losers, widest gap first.
function TradeSigns({ r }: { r: TestResult }) {
  const cols = [
    tc.accessor("label", { header: "Sign before the buy", enableSorting: false, meta: { wrap: true }, cell: (c) => <span className="text-fg">{c.getValue()}</span> }),
    tc.accessor("winners_pct", { header: `Winners (${r.wins})`, meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
    tc.accessor("losers_pct", { header: `Losers (${r.losses})`, meta: { numeric: true }, cell: (c) => whole(c.getValue()) }),
  ];
  return <DataTable data={r.common} columns={cols} rowKey={(x) => x.label} />;
}

function RallyPanels({ x }: { x: TestRallies }) {
  return (
    <div className="mb-4 grid items-start gap-4 min-[1180px]:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
      <Panel title="Rallies caught and missed">
        <div className="px-4 py-3 text-[12px]">
          <dl className="flex flex-col gap-1.5">
            <KV k={`Rises of ${x.rise_pct}% or more`} v={String(x.total)} />
            <KV k="Buy order filled" v={String(x.bought)} strong />
            {x.late_pct != null && <KV k="Rise already over at the buy, average" v={`${x.late_pct}%`} />}
            <KV k="Missed" v={String(x.total - x.bought)} />
          </dl>
          {x.missed.length > 0 && (
            <>
              <h4 className="mt-3 border-t border-hairline pt-3 text-fg-2">Why they were missed</h4>
              <Bars rows={x.missed} />
            </>
          )}
        </div>
      </Panel>
      <Panel title={x.total > x.rows.length ? `Biggest ${x.rows.length} rallies` : "Every rally"}>
        <div className="max-h-[420px] overflow-auto">
          <DataTable scroll={false} className="min-w-[620px]" data={x.rows} columns={rallyColumns} rowKey={(t) => `${t.symbol}${t.low_day}`} initialSort={[{ id: "rise_pct", desc: true }]}
            empty={`No stock rose ${x.rise_pct}% in this period`} />
        </div>
      </Panel>
    </div>
  );
}

// From every dip below a key level to a trade: how many became a buy call, what happened to the calls, where the rest stopped.
function Calls({ r }: { r: TestResult }) {
  const dips = ["now", "trend"].includes(r.rules.split(".")[0]);
  return (
    <div className="px-4 py-3 text-[12px]">
      <dl className="flex flex-col gap-1.5">
        {r.dips > 0 && <KV k={dips ? "Dips below a key level checked" : "Breakouts checked"} v={String(r.dips)} />}
        <KV k="Became a buy call" v={String(r.calls)} strong />
        <KV k="Bought" v={String(r.trades)} />
        {r.unfilled > 0 && <KV k="Price never reached the buy price" v={String(r.unfilled)} />}
        {r.no_money > 0 && <KV k="Not enough free money" v={String(r.no_money)} />}
        {r.blocked > 0 && <KV k="Stopped by your daily or weekly limits" v={String(r.blocked)} />}
      </dl>
      {r.stopped_at.length > 0 && (
        <>
          <h4 className="mt-3 border-t border-hairline pt-3 text-fg-2">Why the other {dips ? "dips" : "breakouts"} were not a buy</h4>
          <Bars rows={r.stopped_at} />
        </>
      )}
    </div>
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
const sc = columnHelper<TestSign>();
const dc = columnHelper<TestDip>();
const lc = columnHelper<TestLuck>();
const bc = columnHelper<TestBottom>();
const xc = columnHelper<TestLoss>();
const kd = columnHelper<TestDipKind>();
const ke = columnHelper<TestExit>();
const kh = columnHelper<TestHold>();
const mc = columnHelper<TestMoney>();
const kc = columnHelper<CheckRow>();
const tc = columnHelper<TestTradeSign>();
const yc = columnHelper<TestRally>();
const rallyColumns = [
  yc.accessor("symbol", { header: "Stock", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
  yc.accessor("rise_pct", { header: "Rise", meta: { numeric: true }, cell: (c) => `+${c.getValue().toFixed(0)}%` }),
  yc.accessor("low_day", { header: "Low", cell: (c) => <span className="num">{day(c.getValue())}</span> }),
  yc.accessor("high_day", { header: "Top", cell: (c) => <span className="num">{c.row.original.running ? "Still rising" : day(c.getValue())}</span> }),
  yc.accessor("why", { header: "What happened", meta: { wrap: true }, cell: (c) => {
    const x = c.row.original;
    return x.bought ? <span className="text-bull">Bought {day(x.bought)}, {x.late_pct}% of the rise over</span> : c.getValue();
  } }),
];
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
