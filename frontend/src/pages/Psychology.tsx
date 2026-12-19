import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { day, money, tone, useShowMoney } from "../format";
import type { PsychologyResult, TraderRun } from "../types";
import { Stat } from "./Dashboard";

// Video 22: fear and greed never get a vote. Guardrails, emotion journal, fear/greed flags, three traders.

const r = (x: number) => `${x >= 0 ? "+" : ""}${x.toFixed(2)}R`;
const TOOLS = [
  "Decide everything before entry: entry, stop, target and management written while calm (Trade management tab).",
  "Risk small enough not to care. Sleep test: if you can't sleep or keep checking candles, the size is wrong, not the strategy.",
  "Set it and step away: alerts on stop, target and management levels instead of watching every candle.",
  "Journal your feelings before, during and after each trade; the pattern shows after 20-30 trades.",
  "Hard rules after wins and losses: step away after two losses in a row, never size up after a big win, honour the daily loss limit.",
  "Think in R, not money: a -1R loss is a planned business expense. Rupee P&L is hidden by default (top bar).",
];

export default function Psychology() {
  const [d, setD] = useState<PsychologyResult | null>(null);
  const [tr, setTr] = useState<TraderRun[]>([]);
  const [showMoney] = useShowMoney();
  const [msg, setMsg] = useState("");
  const load = useCallback(() => api.psychology().then(setD).catch((e) => setMsg(e.message)), []);
  useEffect(() => { load(); api.threeTraders().then((t) => setTr(t.traders)).catch(() => {}); }, [load]);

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
              <thead><tr><th>Plan</th><th>Symbol</th><th>Status</th><th className="num">Result</th><th>Before</th><th>During</th><th>After</th><th>Flags</th></tr></thead>
              <tbody>{d.log.map(({ record: x, flags }) => (
                <tr key={x.plan_id}>
                  <td>{x.plan_id}<div className="muted small">{day(x.created_at)}</div></td><td>{x.symbol}</td>
                  <td>{x.status}{x.status === "planned" && <> <button className="link" onClick={async () => { await api.cancelPlan(x.plan_id); load(); }}>skip</button></>}</td>
                  <td className={`num ${tone(x.result_r ?? 0)}`}>{x.result_r === null ? "–" : r(x.result_r)}</td>
                  {(["before", "during", "after"] as const).map((ph) => (
                    <td key={ph}><select value={x.emotions[ph] ?? ""} onChange={async (e) => { await api.setEmotions(x.plan_id, { [ph]: e.target.value }); load(); }}>
                      <option value="">–</option>{d.emotions.map((m) => <option key={m}>{m}</option>)}</select></td>
                  ))}
                  <td className="small">{flags.length === 0 ? <span className="muted">none</span> : flags.map((f, k) => (
                    <div key={k} className="down" title={f.detail}>{f.side === "fear" ? "😨" : "🤑"} {f.title}</div>
                  ))}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          <p className="muted small">Flags come from what the record shows: fills vs the plan, refused orders, stop and target changes, exit reasons, and timing after wins and losses. Hover a flag for the detail.</p>
        </>}
      </section>

      <section className="card">
        <h2>Emotional fingerprint</h2>
        {d && <>
          <ul className="checklist">{d.fingerprint.insights.map((i) => <li key={i}>{i}</li>)}</ul>
          {d.fingerprint.rows.length > 0 && (
            <table>
              <thead><tr><th>When</th><th>Feeling</th><th className="num">Trades</th><th className="num">Win rate</th><th className="num">Average</th><th className="num">Fear flags</th><th className="num">Greed flags</th></tr></thead>
              <tbody>{d.fingerprint.rows.map((x) => (
                <tr key={x.phase + x.emotion}><td>{x.phase}</td><td>{x.emotion}</td><td className="num">{x.trades}</td><td className="num">{x.win_rate}%</td>
                  <td className={`num ${tone(x.avg_r ?? 0)}`}>{x.avg_r === null ? "–" : r(x.avg_r)}</td><td className="num">{x.fear_flags}</td><td className="num">{x.greed_flags}</td></tr>
              ))}</tbody>
            </table>
          )}
        </>}
      </section>

      <section className="card">
        <h2>Six tools to keep emotion out of execution</h2>
        <ol className="checklist">{TOOLS.map((t) => <li key={t}>{t}</li>)}</ol>
      </section>
    </div>
  );
}
