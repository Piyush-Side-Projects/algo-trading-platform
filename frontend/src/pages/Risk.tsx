import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { day, money, tone } from "../format";
import type { AccountResult, GateRisk, LocationExamples, ParamSpec, PlanResult, ToolsResult } from "../types";
import { Stat } from "./Dashboard";
import { ParamGroup } from "./Analysis";

// Video 20: risk management. Size from the stop, measure in R, cap the losses. No live orders yet.

type Plan = { direction: "bullish" | "bearish"; entry: number; stop: number; target: number | ""; invalidation: number; sweep: number | ""; avgRange: number | ""; prevStop: number | ""; equity: number | "" };
const VIDEO: Plan = { direction: "bullish", entry: 6400, stop: 6320, target: 6640, invalidation: 6340, sweep: 6324, avgRange: 60, prevStop: "", equity: 1_000_000 };
const opt = (v: number | "") => (v === "" ? undefined : v);
const LABELS: Record<string, string> = {
  risk_pct: "Risk per trade (% of equity)", max_position_pct: "Max position (% of equity)", stop_buffer_pct: "Stop buffer (% of price)",
  far_beyond_ranges: "Fixed-distance flag (avg ranges past structure)", min_stop_ranges: "Too-tight flag (avg ranges from entry)",
  management: "Trade management (0 fixed, 1 breakeven, 2 trail)", breakeven_at_r: "Breakeven at (R)", daily_limit_r: "Daily loss limit (R)", weekly_limit_r: "Weekly loss limit (R)",
};
const rupees = (n: number) => `₹${Math.round(n).toLocaleString("en-IN")}`;

export default function Risk() {
  const [specs, setSpecs] = useState<ParamSpec[]>([]);
  const [rp, setRp] = useState<Record<string, number>>({});
  const [gate, setGate] = useState<GateRisk | null>(null);
  const [plan, setPlan] = useState<Plan>(VIDEO);
  const [res, setRes] = useState<PlanResult | null>(null);
  const [tools, setTools] = useState({ risk_pct: 1, compare_pct: 10, losses: 10, win_rate: 40, win_r: 2, loss_r: 1, trades: 100 });
  const [tr, setTr] = useState<ToolsResult | null>(null);
  const [acc, setAcc] = useState({ symbol: "INFY", interval: "1d", start_equity: 1_000_000 });
  const [ar, setAr] = useState<AccountResult | null>(null);
  const [loc, setLoc] = useState<LocationExamples | null>(null);
  useEffect(() => { api.location().then(setLoc).catch(() => {}); }, []);
  const [err, setErr] = useState("");

  const loadGate = useCallback(() => api.gateRisk().then((p) => { setGate(p); setRp((v) => (Object.keys(v).length ? v : p.params)); }), []);
  useEffect(() => { api.riskParams().then(setSpecs).catch((e) => setErr(e.message)); loadGate().catch(() => {}); }, [loadGate]);

  useEffect(() => {
    if (!Object.keys(rp).length) return;
    const t = setTimeout(() => {
      api.riskPlan({ direction: plan.direction, entry: plan.entry, stop: plan.stop, target: opt(plan.target), invalidation: plan.invalidation,
        sweep_extreme: opt(plan.sweep), avg_range: opt(plan.avgRange), previous_stop: opt(plan.prevStop), equity: opt(plan.equity), params: rp })
        .then((r) => { setRes(r); setErr(""); }).catch((e) => setErr(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [plan, rp]);

  useEffect(() => { api.riskTools(tools).then(setTr).catch((e) => setErr(e.message)); }, [tools]);

  useEffect(() => {
    if (!Object.keys(rp).length) return;
    api.riskAccount({ ...acc, risk: rp }).then(setAr).catch((e) => setErr(e.message));
  }, [acc, rp]);

  const num = (k: keyof Plan, allowBlank = false) => (
    <input type="number" step={0.05} value={plan[k] as number | ""} onChange={(e) => setPlan({ ...plan, [k]: e.target.value === "" && allowBlank ? "" : Number(e.target.value) })} />
  );

  return (
    <div className="grid two">
      <section className="card form">
        <h2>Risk settings <span className="muted small">(video 20)</span></h2>
        <p className="muted small">No live orders are wired yet. NSE delivery pays the full amount, so no leverage is assumed: size is whole shares, rounded down, and capped by cash and the max position size.</p>
        <ParamGroup title="Rules" specs={specs} values={rp} set={setRp} labels={LABELS} />
        <button onClick={async () => { try { setGate(await api.setGateRisk(rp)); } catch (e) { setErr((e as Error).message); } }}>Use these in the risk gate</button>
        <p className="muted small">The risk gate (which every order passes, now on the demo broker, later on Kite) keeps its own copy for loss limits, 1R and the order checks. The calculators on this page use the values above straight away.</p>
      </section>

      <div className="stack">
        {err && <div className="card error">{err}</div>}

        <section className="card">
          <h2>Position size and pre-trade checklist</h2>
          <p className="muted small">Position size = risk amount ÷ stop distance. The stop comes from structure (the level that proves the idea wrong, beyond the sweep wick, plus a buffer), never from a money amount.{" "}
            <button className="link" onClick={() => setPlan(VIDEO)}>Load the video's example in INR</button>{" · "}
            <button className="link" onClick={() => setPlan({ ...VIDEO, stop: 6360, invalidation: 6365, sweep: "" })}>…with the tighter stop</button></p>
          <div className="row wrap">
            <label>Direction<select value={plan.direction} onChange={(e) => setPlan({ ...plan, direction: e.target.value as Plan["direction"] })}><option value="bullish">Long</option><option value="bearish">Short (analysis only)</option></select></label>
            <label>Entry{num("entry")}</label>
            <label>Stop{num("stop")}</label>
            <label>Target{num("target", true)}</label>
            <label title="Zone edge, swing low/high or order block edge that proves the trade wrong">Invalidation level{num("invalidation")}</label>
            <label title="Wick of the liquidity sweep, if any">Sweep wick{num("sweep", true)}</label>
            <label title="Average candle range, for the too-tight and fixed-distance checks">Avg range{num("avgRange", true)}</label>
            <label title="Previous stop, to catch a widened stop">Previous stop{num("prevStop", true)}</label>
            <label title="Blank = broker account equity">Equity (₹){num("equity", true)}</label>
          </div>
          {res && <>
            <div className="stats">
              <Stat k={`1R (${res.size.risk_pct}% of ${rupees(res.size.equity)})`} v={rupees(res.size.risk_amount)} />
              <Stat k="Stop distance" v={money(res.size.stop_distance)} />
              <Stat k="Exact size" v={res.size.exact_size.toLocaleString("en-IN", { maximumFractionDigits: 3 })} />
              <Stat k="Shares (whole, rounded down)" v={res.size.shares.toLocaleString("en-IN")} cls={res.size.capped_by ? "down" : ""} />
              <Stat k="Capital required" v={`${rupees(res.size.capital_required)} (${res.size.position_pct}%)`} />
              <Stat k="Loss if stopped" v={`${rupees(res.size.actual_risk)} (${res.size.actual_risk_r.toFixed(2)}R)`} />
              {res.target_r !== null && <Stat k={`At target (1:${res.target_r} on the trade)`} v={`+${rupees(res.target_pnl ?? 0)} (${((res.target_pnl ?? 0) / res.size.risk_amount).toFixed(2)}R)`} cls="up" />}
            </div>
            {res.size.warnings.map((w) => <p key={w} className="small down">⚠ {w}</p>)}
            <h3>Stop check: <span className={res.stop.verdict === "ok" ? "up" : "down"}>{res.stop.verdict}</span> <span className="muted small">(structural stop {money(res.stop.structural_stop)})</span></h3>
            <ul className="checklist">{res.stop.checks.map((c) => <li key={c.name}><b className={c.passed ? "up" : "down"}>{c.passed ? "✓" : "✗"}</b> {c.detail}</li>)}</ul>
            <h3>Pre-trade checklist: <span className={res.ready ? "up" : "down"}>{res.ready ? "ready" : "not ready"}</span></h3>
            <ol className="checklist">{res.checklist.map((c) => <li key={c.name}><b className={c.passed ? "up" : "down"}>{c.passed ? "✓" : "✗"} {c.name}</b>: {c.detail}</li>)}</ol>
          </>}
        </section>

        <section className="card">
          <h2>Loss limits (risk gate)</h2>
          {gate && <>
            <div className="stats">
              <Stat k="Today" v={`${gate.status.day_r.toFixed(2)}R of -${gate.status.daily_limit_r}R`} cls={tone(gate.status.day_r)} />
              <Stat k="This week" v={`${gate.status.week_r.toFixed(2)}R of -${gate.status.weekly_limit_r}R`} cls={tone(gate.status.week_r)} />
              <Stat k="New buys" v={gate.status.blocked ? "blocked" : "allowed"} cls={gate.status.blocked ? "down" : "up"} />
            </div>
            <p className="muted small">{gate.status.reason || `Sells that close positions always go through. ${gate.status.trades_today} result(s) today, ${gate.status.trades_this_week} this week (IST).`}</p>
          </>}
          <button className="link" onClick={() => loadGate()}>Refresh</button>
        </section>

        <section className="card">
          <h2>Losing streaks and recovery</h2>
          <div className="row wrap">
            <label>Risk %<input type="number" step={0.5} value={tools.risk_pct} onChange={(e) => setTools({ ...tools, risk_pct: Number(e.target.value) })} /></label>
            <label>Compare with %<input type="number" step={1} value={tools.compare_pct} onChange={(e) => setTools({ ...tools, compare_pct: Number(e.target.value) })} /></label>
            <label>Losses in a row<input type="number" min={1} max={50} value={tools.losses} onChange={(e) => setTools({ ...tools, losses: Number(e.target.value) })} /></label>
          </div>
          {tr && <div className="row wrap top">
            <table>
              <thead><tr><th>Loss</th><th className="num">At {tools.risk_pct}%: drawdown</th><th className="num">Gain to recover</th><th className="num">At {tools.compare_pct}%: drawdown</th><th className="num">Gain to recover</th></tr></thead>
              <tbody>{tr.streak.map((r, k) => (
                <tr key={r.loss}><td>{r.loss}</td><td className="num">-{r.drawdown_pct.toFixed(1)}%</td><td className="num">+{r.recovery_needed_pct.toFixed(1)}%</td>
                  <td className="num down">-{tr.streak_compare[k].drawdown_pct.toFixed(1)}%</td><td className="num down">+{tr.streak_compare[k].recovery_needed_pct.toFixed(1)}%</td></tr>
              ))}</tbody>
            </table>
            <table>
              <thead><tr><th className="num">Drawdown</th><th className="num">Gain needed to break even</th></tr></thead>
              <tbody>{tr.recovery.map((r) => <tr key={r.drawdown_pct}><td className="num">-{r.drawdown_pct}%</td><td className="num">+{r.recovery_needed_pct}%</td></tr>)}</tbody>
            </table>
          </div>}
        </section>

        <section className="card">
          <h2>Expectancy</h2>
          <div className="row wrap">
            <label>Win rate %<input type="number" value={tools.win_rate} onChange={(e) => setTools({ ...tools, win_rate: Number(e.target.value) })} /></label>
            <label>Win (R)<input type="number" step={0.5} value={tools.win_r} onChange={(e) => setTools({ ...tools, win_r: Number(e.target.value) })} /></label>
            <label>Loss (R)<input type="number" step={0.5} value={tools.loss_r} onChange={(e) => setTools({ ...tools, loss_r: Number(e.target.value) })} /></label>
            <label>Trades<input type="number" value={tools.trades} onChange={(e) => setTools({ ...tools, trades: Number(e.target.value) })} /></label>
          </div>
          {tr && <>
            <div className="stats">
              <Stat k="Per trade" v={`${tr.expectancy.per_trade_r >= 0 ? "+" : ""}${tr.expectancy.per_trade_r.toFixed(2)}R`} cls={tone(tr.expectancy.per_trade_r)} />
              <Stat k={`Over ${tr.expectancy.trades} trades`} v={`${tr.expectancy.net_r >= 0 ? "+" : ""}${tr.expectancy.net_r}R`} cls={tone(tr.expectancy.net_r)} />
              <Stat k={`≈ return at ${tools.risk_pct}%`} v={`${tr.expectancy.approx_return_pct}% (compounded ${tr.expectancy.compounded_return_pct}%)`} />
              <Stat k="Break-even win rate" v={`${tr.expectancy.breakeven_win_rate}%`} />
            </div>
            <p className="muted small">{tr.expectancy.wins} wins × {tools.win_r}R = +{tr.expectancy.win_r_total}R; {tr.expectancy.losses} losses × {tools.loss_r}R = {tr.expectancy.loss_r_total}R. This only holds if every loss stays capped at 1R.</p>
          </>}
        </section>

        {loc && <section className="card">
          <h2>Location and R <span className="muted small">(videos 24 to 31: each example shown as the video told it, then on an NSE stock with the same R)</span></h2>
          <Original o={loc.comparison.original} />
          <p className="small"><b>NSE version</b>: {loc.comparison.market}</p>
          <ol className="checklist small">{loc.comparison.steps.map((t) => <li key={t}>{t}</li>)}</ol>
          <table>
            <thead><tr><th>Trader</th><th>Half</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Risk</th><th className="num">Reward to high</th><th className="num">R</th></tr></thead>
            <tbody>{loc.comparison.rows.map((r) => (
              <tr key={r.trader}><td>{r.trader}</td><td className={r.half === "discount" ? "up" : "down"}>{r.half} ({r.position_pct.toFixed(0)}%)</td>
                <td className="num">{money(r.entry)}</td><td className="num">{money(r.stop)}</td><td className="num">₹{r.risk}</td><td className="num">₹{r.reward}</td>
                <td className={`num ${r.r_multiple >= 3 ? "up" : "down"}`}><b>{r.r_multiple.toFixed(2)}R</b></td></tr>
            ))}</tbody>
          </table>
          <p className="muted small">{loc.comparison.note}</p>
          <h3>Full example: discount + order block + sweep</h3>
          <Original o={loc.example.original} />
          <p className="small"><b>NSE version</b>: {loc.example.market}. Step by step:</p>
          <ol className="checklist">{loc.example.steps.map((s) => <li key={s.step}><b>{s.step}</b>: {s.detail}</li>)}</ol>
          <div className="stats">
            <Stat k="Entry / stop / target" v={`${money(loc.example.entry)} / ${money(loc.example.stop)} / ${money(loc.example.target)}`} />
            <Stat k="Location" v={`discount (${loc.example.position_pct.toFixed(0)}%)`} cls="up" />
            <Stat k="Reward : risk" v={`${loc.example.r_multiple.toFixed(1)}R`} cls="up" />
            <Stat k="If it works" v={`+${loc.example.r_multiple.toFixed(0)}R (${rupees(loc.example.reward)})`} cls="up" />
            <Stat k="If stopped" v={`-1R (${rupees(loc.example.risk)})`} cls="down" />
          </div>
          <p className="muted small">On NSE delivery only the long side applies. {loc.example.bearish}</p>
          <h3>Breaker vs mitigation block (video 26)</h3>
          <p className="small muted"><b>Video's original</b> ({loc.breaker.original.market}): {loc.breaker.original.summary.join(" ")}</p>
          <p className="small"><b>NSE version</b>: {loc.breaker.market}, same R. Step by step:</p>
          <ol className="checklist small">{loc.breaker.steps.map((t) => <li key={t}>{t}</li>)}</ol>
          <table>
            <thead><tr><th>Case</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th className="num">Risk</th><th className="num">Shares</th><th className="num">If it works</th></tr></thead>
            <tbody>{loc.breaker.rows.map((r) => (
              <tr key={r.case}><td>{r.case}</td><td className="num">{money(r.entry)}</td><td className="num">{money(r.stop)}</td><td className="num">{money(r.target)}</td>
                <td className="num">{r.risk_pct}%</td><td className="num">{r.shares}{r.capped_shares < r.shares ? ` (cap ${r.capped_shares})` : ""}</td><td className="num up"><b>+{r.result_r}R</b></td></tr>
            ))}</tbody>
          </table>
          <p className="muted small">{loc.breaker.note}</p>
          <h3>Inducement: early buyer vs patient trader (video 25)</h3>
          <Original o={loc.inducement.original} />
          <p className="small"><b>NSE version</b>: {loc.inducement.market}. Step by step:</p>
          <ol className="checklist small">{loc.inducement.steps.map((t) => <li key={t}>{t}</li>)}</ol>
          <table>
            <thead><tr><th>Trader</th><th>Entry and zone</th><th className="num">Stop</th><th className="num">Target</th><th className="num">Result</th></tr></thead>
            <tbody>{loc.inducement.rows.map((r) => (
              <tr key={r.trader}><td>{r.trader}</td><td className="small">{money(r.entry)} ({r.zone})</td><td className="num">{money(r.stop)}</td>
                <td className="num">{money(r.target)}</td><td className={`num ${r.result_r > 0 ? "up" : "down"}`}><b>{r.result_r > 0 ? "+" : ""}{r.result_r}R</b> ({r.result_rupees < 0 ? "-" : "+"}{rupees(Math.abs(r.result_rupees))})</td></tr>
            ))}</tbody>
          </table>
          <p className="muted small">{loc.inducement.note}</p>
          <h3>Sweep vs real breakout (video 28)</h3>
          <p className="small">The video trades gold on 15-minute charts. Below, each trade is shown first as the video told it, then as the same lesson on an NSE stock (₹1,500, Daily candles, delivery, 1R = {rupees(loc.breaks.one_r)}). The R multiples are kept the same, so the lesson holds.</p>
          {loc.breaks.examples.map((ex) => (
            <div key={ex.title}>
              <h4>{ex.title}</h4>
              <div className="grid two">
                <div>
                  <p className="small muted"><b>Video's original</b>: {ex.original.market}, {ex.original.direction}</p>
                  <ol className="checklist small">{ex.original.story.map((t) => <li key={t}>{t}</li>)}</ol>
                  <p className="small">Entry {ex.original.entry.toLocaleString("en-IN")} · stop {ex.original.stop.toLocaleString("en-IN")} · target {ex.original.target.toLocaleString("en-IN")} = <b>{ex.original.rr}R</b></p>
                </div>
                <div>
                  <p className="small"><b>NSE version</b>: {ex.nse.market}, {ex.nse.direction}</p>
                  <p className="small muted">{ex.nse.why_changed}</p>
                  <ol className="checklist small">{ex.nse.steps.map((t) => <li key={t}>{t}</li>)}</ol>
                  <div className="stats">
                    <Stat k="Entry / stop / target" v={`₹${money(ex.nse.entry)} / ₹${money(ex.nse.stop)} / ₹${money(ex.nse.target)}`} />
                    <Stat k="Shares for 1R" v={`${ex.nse.shares} (${rupees(ex.nse.position)})`} />
                    <Stat k="If it works" v={`+${ex.nse.rr}R (${rupees(ex.nse.win_rupees)})`} cls="up" />
                    <Stat k="If stopped" v={`-1R (${rupees(ex.nse.risk_rupees)})`} cls="down" />
                  </div>
                </div>
              </div>
            </div>
          ))}
          <p className="small"><b>{loc.breaks.takeaway}</b> {loc.breaks.breakout_candle_entry.note}</p>
          <h3>Power of 3 / AMD (video 29)</h3>
          <div className="grid two">
            <div>
              <p className="small muted"><b>Video's original</b>: {loc.amd.original.market}</p>
              <ol className="checklist small">{loc.amd.original.story.map((t) => <li key={t}>{t}</li>)}</ol>
              <p className="small">Entry {loc.amd.original.entry.toLocaleString("en-IN")} · stop {loc.amd.original.stop.toLocaleString("en-IN")} · target {loc.amd.original.target.toLocaleString("en-IN")} = <b>{loc.amd.original.rr}R</b></p>
            </div>
            <div>
              <p className="small"><b>NSE version</b>: {loc.amd.nse.market}, same R</p>
              <p className="small muted">{loc.amd.nse.why_changed}</p>
              <ol className="checklist small">{loc.amd.nse.steps.map((t) => <li key={t}>{t}</li>)}</ol>
              <div className="stats">
                <Stat k="Entry / stop / target" v={`₹${money(loc.amd.nse.entry)} / ₹${money(loc.amd.nse.stop)} / ₹${money(loc.amd.nse.target)}`} />
                <Stat k="Shares for 1R" v={`${loc.amd.nse.shares} (${rupees(loc.amd.nse.position)})`} />
                <Stat k="If it works" v={`+${loc.amd.nse.rr}R (${rupees(loc.amd.nse.win_rupees)})`} cls="up" />
                <Stat k="If stopped" v={`-1R (${rupees(loc.amd.nse.risk_rupees)})`} cls="down" />
              </div>
              <p className="small muted">{loc.amd.candle.read}</p>
            </div>
          </div>
          <h3>Optimal Trade Entry (video 30)</h3>
          <div className="grid two">
            <div>
              <p className="small muted"><b>Video's original</b>: {loc.ote.original.market}</p>
              <ol className="checklist small">{loc.ote.original.story.map((t) => <li key={t}>{t}</li>)}</ol>
              <p className="small">Entry {loc.ote.original.entry.toLocaleString("en-IN")} · stop {loc.ote.original.stop.toLocaleString("en-IN")} · T1 {loc.ote.original.t1.toLocaleString("en-IN")} = <b>{loc.ote.original.r_t1}R</b> · final {loc.ote.original.final.toLocaleString("en-IN")} = <b>{loc.ote.original.r_final}R</b></p>
            </div>
            <div>
              <p className="small"><b>NSE version</b>: {loc.ote.nse.market}, same R</p>
              <p className="small muted">{loc.ote.nse.why_changed}</p>
              <ol className="checklist small">{loc.ote.nse.steps.map((t) => <li key={t}>{t}</li>)}</ol>
              <div className="stats">
                <Stat k="Entry / stop" v={`₹${money(loc.ote.nse.entry)} / ₹${money(loc.ote.nse.stop)}`} />
                <Stat k="Shares for 1R" v={`${loc.ote.nse.shares} (${rupees(loc.ote.nse.position)})`} />
                <Stat k="Half at T1" v={`+${loc.ote.nse.r_t1}R on half (${rupees(loc.ote.nse.t1_rupees)})`} cls="up" />
                <Stat k="Half at final" v={`+${loc.ote.nse.r_final}R on half (${rupees(loc.ote.nse.final_rupees)})`} cls="up" />
                <Stat k="Whole trade" v={`+${loc.ote.nse.both_r}R`} cls="up" />
                <Stat k="If stopped" v={`-1R (${rupees(loc.ote.nse.risk_rupees)})`} cls="down" />
              </div>
              <p className="small muted">{loc.ote.stop_at_79.note}</p>
            </div>
          </div>
          <h3>The 7-stage entry model (video 31)</h3>
          <div className="grid two">
            <div>
              <p className="small muted"><b>Video's original</b>: {loc.seven_stage.original.market}</p>
              <ul className="checklist small">{loc.seven_stage.original.stages.map(([k, t]) => <li key={k}><b>{k}</b>: {t}</li>)}</ul>
              <p className="small">Sell {loc.seven_stage.original.entry.toLocaleString("en-IN")} · stop {loc.seven_stage.original.stop.toLocaleString("en-IN")} · T1 {loc.seven_stage.original.t1.toLocaleString("en-IN")} = <b>{loc.seven_stage.original.r_t1}R</b> · final {loc.seven_stage.original.final.toLocaleString("en-IN")} = <b>{loc.seven_stage.original.r_final}R</b></p>
            </div>
            <div>
              <p className="small"><b>NSE version</b>: {loc.seven_stage.nse.market}, same R</p>
              <p className="small muted">{loc.seven_stage.nse.why_changed}</p>
              <ul className="checklist small">{loc.seven_stage.nse.stages.map(([k, t]) => <li key={k}><b>{k}</b>: {t}</li>)}</ul>
              <div className="stats">
                <Stat k="Buy / stop" v={`₹${money(loc.seven_stage.nse.entry)} / ₹${money(loc.seven_stage.nse.stop)}`} />
                <Stat k="Shares for 1R" v={`${loc.seven_stage.nse.shares} (${rupees(loc.seven_stage.nse.position)})`} />
                <Stat k="T1 / final" v={`+${loc.seven_stage.nse.r_t1}R / +${loc.seven_stage.nse.r_final}R`} cls="up" />
                <Stat k="Half at each" v={`+${loc.seven_stage.nse.both_r}R`} cls="up" />
                <Stat k="If stopped" v={`-1R (${rupees(loc.seven_stage.nse.risk_rupees)})`} cls="down" />
              </div>
              <p className="small"><b>Sit on your hands when:</b></p>
              <ul className="checklist small">{loc.seven_stage.skip.map((t) => <li key={t}>{t}</li>)}</ul>
            </div>
          </div>
        </section>}

        <section className="card">
          <h2>Chart setups in R <span className="muted small">(meaningful confluence setups, video 19)</span></h2>
          <div className="row wrap">
            <label>Symbol<input value={acc.symbol} onChange={(e) => setAcc({ ...acc, symbol: e.target.value.toUpperCase() })} /></label>
            <label>Interval<select value={acc.interval} onChange={(e) => setAcc({ ...acc, interval: e.target.value })}><option value="1d">Daily</option><option value="4h">4H</option></select></label>
            <label>Start equity (₹)<input type="number" value={acc.start_equity} onChange={(e) => setAcc({ ...acc, start_equity: Number(e.target.value) })} /></label>
          </div>
          {ar && <>
            <div className="stats">
              <Stat k="Management" v={ar.management} />
              <Stat k="Net" v={`${ar.net_r >= 0 ? "+" : ""}${ar.net_r}R`} cls={tone(ar.net_r)} />
              <Stat k="Win rate" v={ar.win_rate === null ? "–" : `${ar.win_rate}%`} />
              <Stat k="Max drawdown" v={`${ar.max_drawdown_pct}%`} />
              <Stat k="Longest losing streak" v={String(ar.longest_losing_streak)} />
            </div>
            {ar.trades.length === 0 ? <p className="muted">No closed setups on this chart.</p> : (
              <table>
                <thead><tr><th>Entry</th><th>Zone</th><th>Side</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Shares</th><th className="num">1R</th><th>Outcome</th><th className="num">Result</th><th className="num">Equity after</th></tr></thead>
                <tbody>{ar.trades.map((t) => (
                  <tr key={t.entry_index} title={t.capped_by ? `Size cut by ${t.capped_by}: the trade risked less than 1R` : ""}>
                    <td>{day(t.entry_ts)}</td><td className="small">{t.zone} ({t.grade})</td>
                    <td className={t.direction === "bullish" ? "up" : "down"}>{t.direction === "bullish" ? "long" : "short"}</td>
                    <td className="num">{money(t.entry)}</td><td className="num">{money(t.stop)}</td>
                    <td className="num">{t.shares.toLocaleString("en-IN")}{t.capped_by ? " ⚠" : ""}</td><td className="num">{rupees(t.one_r)}</td>
                    <td className="small">{t.outcome}{t.stop_moves ? ` (stop moved ${t.stop_moves}×)` : ""}</td>
                    <td className={`num ${tone(t.result_r)}`}>{t.result_r >= 0 ? "+" : ""}{t.result_r.toFixed(2)}R</td>
                    <td className="num">{rupees(t.equity_after)}</td>
                  </tr>
                ))}</tbody>
              </table>
            )}
            <p className="muted small">One trade at a time. Each is sized from equity at its entry (1R = risk % of current equity) and managed by the rule in the settings. ⚠ = size cut by cash or the max position size, so the result is less than the trade's full R. {ar.open_trades ? `${ar.open_trades} setup(s) still open are left out.` : ""} Simulated data: says nothing about real stocks.</p>
          </>}
        </section>
      </div>
    </div>
  );
}

function Original({ o }: { o: { market: string; summary: string[] } }) {
  return <p className="small muted"><b>Video's original</b> ({o.market}): {o.summary.join(" ")}</p>;
}
