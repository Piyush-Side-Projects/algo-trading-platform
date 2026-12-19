import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { day, money, tone, useShowMoney } from "../format";
import type { ComparisonRow, DoublingResult, PsychologyResult, TiltInfo, TraderRun, TriggerRule } from "../types";
import { Stat } from "./Dashboard";

// Video 22: fear and greed never get a vote. Guardrails, fear/greed flags, three traders. Feelings live in the trade journal.

const r = (x: number) => `${x >= 0 ? "+" : ""}${x.toFixed(2)}R`;
const TOOLS = [
  "Decide everything before entry: entry, stop, target and management written while calm (Trade management tab).",
  "Risk small enough not to care. Sleep test: if you can't sleep or keep checking candles, the size is wrong, not the strategy.",
  "Set it and step away: alerts on stop, target and management levels instead of watching every candle.",
  "Journal your feelings before, during and after each trade in the trade journal (Trade management tab); the pattern shows after 20-30 trades.",
  "Hard rules after wins and losses: step away after two losses in a row, never size up after a big win, honour the daily loss limit.",
  "Think in R, not money: a -1R loss is a planned business expense. Rupee P&L is hidden by default (top bar).",
];

export default function Psychology() {
  const [d, setD] = useState<PsychologyResult | null>(null);
  const [tr, setTr] = useState<TraderRun[]>([]);
  const [showMoney] = useShowMoney();
  const [msg, setMsg] = useState("");
  const [ti, setTi] = useState<TiltInfo | null>(null);
  const [rules, setRules] = useState<TriggerRule[]>([]);
  const [dd, setDd] = useState({ start_risk_pct: 1, multiplier: 2, losses: 4 });
  const [dr, setDr] = useState<DoublingResult | null>(null);
  const [rv, setRv] = useState<ComparisonRow[]>([]);
  const load = useCallback(() => Promise.all([api.psychology().then(setD), api.tilt().then((t) => { setTi(t); setRules(t.rules); })]).catch((e) => setMsg(e.message)), []);
  useEffect(() => { load(); api.threeTraders().then((t) => setTr(t.traders)).catch(() => {}); api.revenge().then(setRv).catch(() => {}); }, [load]);
  useEffect(() => { api.doubling(dd).then(setDr).catch(() => {}); }, [dd]);

  const g = d?.guard;
  return (
    <div className="stack">
      {msg && <div className="card error">{msg}</div>}
      <section className="card">
        <h2>Guardrails now <span className="muted small">(video 22; enforced by the risk gate on every new buy)</span></h2>
        {g && <>
          <div className="stats">
            <Stat k="New buys" v={g.blocked ? "paused" : "allowed"} cls={g.blocked ? "down" : "up"} />
            <Stat k="Losses in a row today" v={String(g.losses_in_a_row_today)} cls={g.losses_in_a_row_today ? "down" : ""} />
            <Stat k="Big win today" v={g.big_win_today_r === null ? "none" : r(g.big_win_today_r)} />
            <Stat k="Max risk now" v={g.max_risk_pct_now === null ? "normal (1R)" : `${g.max_risk_pct_now.toFixed(2)}% (no sizing up)`} />
            <Stat k="New trades today" v={String(g.new_trades_today)} />
            <Stat k="Sleep test: open risk" v={`${g.open_risk_r.toFixed(2)}R in ${g.open_trades} trade(s)`} />
          </div>
          <p className={`small ${g.blocked ? "down" : "muted"}`}>{g.reason || "Change the thresholds on the Risk tab (pause after losses, big win, after a big win, new trades a day)."}</p>
        </>}
      </section>

      <section className="card">
        <h2>Tilt check <span className="muted small">(video 23; two or more signs at once = stop trading)</span></h2>
        {ti && <>
          <div className="stats">
            <Stat k="Tilt score today" v={`${ti.status.tilt_score} / 7`} cls={ti.status.tilt_score >= 2 ? "down" : ti.status.tilt_score ? "" : "up"} />
            <Stat k="New buys" v={ti.status.blocked ? "stopped" : "allowed"} cls={ti.status.blocked ? "down" : "up"} />
            <Stat k="Losses in a row" v={String(ti.status.losses_in_a_row)} />
            <Stat k="Risk today" v={ti.status.risk_factor === 1 ? "full" : `${ti.status.risk_factor}x`} cls={ti.status.risk_factor < 1 ? "down" : ""} />
            {ti.status.cooldown_until && <Stat k="Break until" v={new Date(ti.status.cooldown_until).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) + " IST"} cls="down" />}
          </div>
          {ti.status.reason && <p className="small down">{ti.status.reason}</p>}
          {ti.status.risk_reasons.length > 0 && <p className="small">Risk cut: {ti.status.risk_reasons.join("; ")}.</p>}
          <h3>The seven warning signs</h3>
          <ol className="checklist">{Object.entries(ti.signs).map(([k, v]) => (
            <li key={k}><b className={ti.status.tilt_signs_today.includes(k) ? "down" : "up"}>{ti.status.tilt_signs_today.includes(k) ? "⚠" : "✓"}</b> {v}
              <span className="muted small"> {ti.manual_signs.includes(k) ? "(tick it on the journal row)" : "(detected)"}</span></li>
          ))}</ol>
          <h3>Personal trigger rules</h3>
          <p className="muted small">Audit your worst days and attach a rule to each trigger. Triggers: {ti.triggers.join(", ")} (the last three are noted on journal rows).</p>
          <table>
            <thead><tr><th>Trigger</th><th>Action</th><th className="num">Minutes</th><th /></tr></thead>
            <tbody>{rules.map((r, k) => (
              <tr key={k}>
                <td><select value={r.trigger} onChange={(e) => setRules(rules.map((x, j) => j === k ? { ...x, trigger: e.target.value } : x))}>{ti.triggers.map((t) => <option key={t}>{t}</option>)}</select></td>
                <td><select value={r.action} onChange={(e) => setRules(rules.map((x, j) => j === k ? { ...x, action: e.target.value as TriggerRule["action"] } : x))}>
                  <option value="break">break</option><option value="stop_day">stop for the day</option><option value="half_risk">half risk</option></select></td>
                <td className="num"><input type="number" style={{ width: 80 }} value={r.minutes} onChange={(e) => setRules(rules.map((x, j) => j === k ? { ...x, minutes: Number(e.target.value) } : x))} /></td>
                <td><button className="link" onClick={() => setRules(rules.filter((_, j) => j !== k))}>remove</button></td>
              </tr>
            ))}</tbody>
          </table>
          <div className="row"><button className="link" onClick={() => setRules([...rules, { trigger: "loss", action: "break", minutes: 60 }])}>+ add rule</button>
            <button onClick={async () => { await api.setTriggerRules(rules); load(); }}>Save rules</button></div>
          <h3>Recovery after a bad tilt day</h3>
          <ol className="checklist">
            <li>Stop for the rest of the day (the gate does this when the tilt stop or the daily loss limit fires).</li>
            <li>Next session at {ti.status.recovery_day ? <b className="down">half risk (today)</b> : "half risk"}: applied automatically.</li>
            <li>Once calm, tag each trade Plan or Tilt in the journal (Trade management tab). It usually shows the strategy wasn't the problem.</li>
            <li>Forgive yourself, note the trigger on the journal row and add a rule above so a bad day doesn't become a bad month.</li>
          </ol>
        </>}
      </section>

      <section className="card">
        <h2>The maths of tilt</h2>
        <div className="row wrap">
          <label>First risk %<input type="number" step={0.5} value={dd.start_risk_pct} onChange={(e) => setDd({ ...dd, start_risk_pct: Number(e.target.value) })} /></label>
          <label>Multiply after each loss<input type="number" step={0.5} value={dd.multiplier} onChange={(e) => setDd({ ...dd, multiplier: Number(e.target.value) })} /></label>
          <label>Losses<input type="number" value={dd.losses} onChange={(e) => setDd({ ...dd, losses: Number(e.target.value) })} /></label>
        </div>
        {dr && <>
          <table>
            <thead><tr><th>Loss</th><th className="num">Risk</th><th className="num">Lost (₹10 lakh)</th><th className="num">Total</th><th className="num">At 1% instead</th></tr></thead>
            <tbody>{dr.rows.map((x) => <tr key={x.loss}><td>{x.loss}</td><td className="num">{x.risk_pct}%</td><td className="num down">₹{Math.round(x.loss_amount).toLocaleString("en-IN")}</td>
              <td className="num down">-{x.drawdown_pct}%</td><td className="num">-{(x.normal_total_loss / 10_000).toFixed(0)}%</td></tr>)}</tbody>
          </table>
          <p className="small">Doubling down: <b className="down">-{dr.drawdown_pct}%</b> in one session, needing <b>+{dr.recovery_needed_pct}%</b> to get back. At a steady 1%: -{dr.normal_drawdown_pct}%. The first loss is the cheapest one.</p>
        </>}
        <h3>After a -1R stop-out: revenge vs planned (the video's prices in INR)</h3>
        <table>
          <thead><tr><th>Approach</th><th>What happens</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Risk</th><th className="num">Trade</th><th className="num">Day</th>{showMoney && <th className="num">Day ₹</th>}</tr></thead>
          <tbody>{rv.map((x) => (
            <tr key={x.approach}><td><b className={x.approach.startsWith("Revenge") ? "down" : "up"}>{x.approach}</b></td>
              <td className="small">{x.action}<br /><span className="muted">{x.note}{x.capital > 1_000_000 ? ` Needs ₹${Math.round(x.capital).toLocaleString("en-IN")}: delivery can't fund it.` : ""}</span></td>
              <td className="num">{money(x.entry)}</td><td className="num">{money(x.stop)}</td><td className="num">{x.risk_pct}%</td>
              <td className={`num ${tone(x.trade_r)}`}>{r(x.trade_r)}</td><td className={`num ${tone(x.day_r)}`}><b>{r(x.day_r)}</b></td>
              {showMoney && <td className={`num ${tone(x.day_rupees)}`}>{Math.round(x.day_rupees).toLocaleString("en-IN")}</td>}</tr>
          ))}</tbody>
        </table>
      </section>

      <section className="card">
        <h2>One setup, three traders <span className="muted small">(the video's example in INR)</span></h2>
        <p className="muted small">₹10,00,000 account. Setup: bullish structure, sweep inside a demand zone. Entry ₹6,400, stop ₹6,320 (₹80), target ₹6,640 (3R). A normal pullback to ₹6,410 comes before the rally.</p>
        <table>
          <thead><tr><th>Trader</th><th>What happened</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Risk</th><th className="num">Shares</th><th className="num">Exit</th><th className="num">Result (1% R)</th><th className="num">In own risk</th>{showMoney && <th className="num">₹</th>}</tr></thead>
          <tbody>{tr.map((t) => (
            <tr key={t.name}>
              <td><b className={t.name === "Planned" ? "up" : "down"}>{t.name}</b></td>
              <td className="small">{t.story}<br /><span className="muted">{t.lesson}{t.capital > 1_000_000 ? ` Needs ₹${Math.round(t.capital).toLocaleString("en-IN")}: impossible in delivery, the risk gate refuses it.` : ""}</span></td>
              <td className="num">{money(t.entry)}</td><td className="num">{money(t.stop)}</td><td className="num">{t.risk_pct}%</td>
              <td className="num">{t.shares}</td><td className="num">{money(t.exit_price)}</td>
              <td className={`num ${tone(t.result_r)}`}><b>{r(t.result_r)}</b></td><td className={`num ${tone(t.result_own_r)}`}>{r(t.result_own_r)}</td>
              {showMoney && <td className={`num ${tone(t.pnl)}`}>{Math.round(t.pnl).toLocaleString("en-IN")}</td>}
            </tr>
          ))}</tbody>
        </table>
      </section>

      <section className="card">
        <h2>Trade log with fear and greed flags</h2>
        {d && <>
          <div className="stats">
            <Stat k="Fear flags" v={String(d.fear_count)} cls={d.fear_count ? "down" : ""} />
            <Stat k="Greed flags" v={String(d.greed_count)} cls={d.greed_count ? "down" : ""} />
            {Object.entries(d.by_code).map(([k, v]) => <Stat key={k} k={k.replace(/_/g, " ")} v={String(v)} />)}
          </div>
          {d.log.length === 0 ? <p className="muted">No plans or trades yet. Write a plan on the Trade management tab.</p> : (
            <table>
              <thead><tr><th>Plan</th><th>Symbol</th><th>Status</th><th className="num">Result</th><th>Flags</th></tr></thead>
              <tbody>{d.log.map(({ record: x, flags }) => (
                <tr key={x.plan_id}>
                  <td>{x.plan_id}<div className="muted small">{day(x.created_at)}</div></td><td>{x.symbol}</td>
                  <td>{x.status}{x.status === "planned" && <> <button className="link" onClick={async () => { await api.cancelPlan(x.plan_id); load(); }}>skip</button></>}</td>
                  <td className={`num ${tone(x.result_r ?? 0)}`}>{x.result_r === null ? "–" : r(x.result_r)}</td>
                  <td className="small">{flags.length === 0 ? <span className="muted">none</span> : flags.map((f, k) => (
                    <div key={k} className="down" title={f.detail}>{f.side === "fear" ? "😨" : "🤑"} {f.title}</div>
                  ))}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          <p className="muted small">Flags come from what the record shows: fills vs the plan, refused orders, stop and target changes, exit reasons, and timing after wins and losses. Hover a flag for the detail. Feelings and the emotional fingerprint are in the trade journal (Trade management tab).</p>
        </>}
      </section>

      <section className="card">
        <h2>Six tools to keep emotion out of execution</h2>
        <ol className="checklist">{TOOLS.map((t) => <li key={t}>{t}</li>)}</ol>
      </section>
    </div>
  );
}
