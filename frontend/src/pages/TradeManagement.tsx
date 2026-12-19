import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { day, money, tone } from "../format";
import type { AmendResult, ExampleResult, Journal, PartialCase, StylesResult, TradePlan } from "../types";
import { Stat } from "./Dashboard";

// Video 21: trade management. The plan is written before entry and executed, not felt.

const MODES = { leave: "Leave it alone", breakeven_after_bos: "Breakeven only after a BOS in favour", trail_structure: "Trail below each new higher low after a BOS" } as const;
type Mode = keyof typeof MODES;
const EXITS = { zone_close: "Close back through the zone", opposing_choch: "Opposing CHoCH (entry timeframe)", news: "Major scheduled event", time_stop: "Time stop" };
const r = (x: number) => `${x >= 0 ? "+" : ""}${x.toFixed(2)}R`;

export default function TradeManagement() {
  const [f, setF] = useState({
    symbol: "INFY", entry: 6400, stop: 6320, t1: 6480, t1pct: 50, t2: 6640, timeframe: "1d", mode: "breakeven_after_bos" as Mode,
    beLevel: 6520 as number | "", zone: 6330 as number | "", choch: true, news: "", timeStop: 12, progress: 1, note: "", grade: "B", invalidation: 6330 as number | "", checklist: false,
    rangeLow: "" as number | "", rangeHigh: "" as number | "", inducement: "" as number | "", zoneKind: "",
    breakSide: "" as "" | "up" | "down", breakVerdict: "" as "" | "sweep" | "breakout" | "mixed" | "developing",
    periodOpen: "" as number | "", manipLow: "" as number | "",
    oteOrigin: "" as number | "", oteExtreme: "" as number | "", entryMethod: "" as "" | "limit" | "confirm",
    sevenStage: false, stagesPassed: "" as number | "", firstFailed: "", rulesVersion: "",
  });
  const [plans, setPlans] = useState<TradePlan[]>([]);
  const [amendFor, setAmendFor] = useState<Record<string, { stop: string; tf: string; bos: boolean }>>({});
  const [amendRes, setAmendRes] = useState<Record<string, AmendResult>>({});
  const [pm, setPm] = useState({ partial_pct: 50, partial_at_r: 1, target_r: 3 });
  const [pc, setPc] = useState<PartialCase[]>([]);
  const [ex, setEx] = useState<Record<string, ExampleResult>>({});
  const [st, setSt] = useState({ symbol: "INFY", interval: "1d", partial_pct: 50, time_stop: 12 });
  const [sr, setSr] = useState<StylesResult | null>(null);
  const [jr, setJr] = useState<Journal | null>(null);
  const [msg, setMsg] = useState("");

  const load = useCallback(() => Promise.all([api.plans().then(setPlans), api.journal().then(setJr)]), []);
  useEffect(() => { load().catch((e) => setMsg(e.message)); api.example("A").then((a) => api.example("B").then((b) => setEx({ A: a, B: b }))).catch(() => {}); }, [load]);
  useEffect(() => { api.partials(pm).then(setPc).catch(() => {}); }, [pm]);
  useEffect(() => {
    api.styles({ symbol: st.symbol, interval: st.interval, partial_pct: st.partial_pct, rules: { time_stop_candles: st.time_stop } }).then(setSr).catch((e) => setMsg(e.message));
  }, [st]);

  async function save() {
    try {
      const news = f.news.split(/[\s,]+/).filter(Boolean);
      const p = await api.createPlan({
        symbol: f.symbol, direction: "bullish", entry: f.entry, stop: f.stop, note: f.note, setup_grade: f.grade || null, checklist_done: f.checklist, invalidation: f.invalidation === "" ? null : f.invalidation,
        range_low: f.rangeLow === "" ? null : f.rangeLow, range_high: f.rangeHigh === "" ? null : f.rangeHigh,
        inducement_level: f.inducement === "" ? null : f.inducement, zone_kind: f.zoneKind || null,
        break_side: f.breakSide || null, break_verdict: f.breakVerdict || null,
        period_open: f.periodOpen === "" ? null : f.periodOpen, manipulation_low: f.manipLow === "" ? null : f.manipLow,
        ote_origin: f.oteOrigin === "" ? null : f.oteOrigin, ote_extreme: f.oteExtreme === "" ? null : f.oteExtreme, entry_method: f.entryMethod || null,
        entry_model: f.sevenStage ? "seven_stage" : null, stages_passed: f.sevenStage && f.stagesPassed !== "" ? f.stagesPassed : null,
        first_failed_stage: f.sevenStage ? f.firstFailed || null : null, rules_version: f.sevenStage ? f.rulesVersion || null : null,
        targets: [{ price: f.t1, close_pct: f.t1pct, label: "T1" }, { price: f.t2, close_pct: 100, label: "T2" }],
        rules: { timeframe: f.timeframe, stop_mode: f.mode, breakeven_level: f.beLevel === "" ? null : f.beLevel, exit_zone_close: f.zone === "" ? null : f.zone,
          exit_on_opposing_choch: f.choch, news_dates: news, time_stop_candles: f.timeStop, time_stop_progress_r: f.progress },
      });
      setMsg(`Saved ${p.id}. Place the buy on the Orders tab with this plan; it locks when the order fills.`);
      await load();
    } catch (e) { setMsg((e as Error).message); }
  }

  const n = (k: keyof typeof f, step = 0.05, blank = false) => (
    <input type="number" step={step} value={f[k] as number | ""} onChange={(e) => setF({ ...f, [k]: e.target.value === "" && blank ? "" : Number(e.target.value) })} />
  );

  return (
    <div className="grid two">
      <section className="card form">
        <h2>Write the plan <span className="muted small">(before entry, video 21)</span></h2>
        <p className="muted small">Your calm self writes the rules; your emotional self only executes them. Saved plans lock once their order fills: targets can't move and the stop only moves toward profit.</p>
        <label>Symbol<input value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.target.value.toUpperCase() })} /></label>
        <div className="row wrap"><label>Entry{n("entry")}</label><label>Stop (structural){n("stop")}</label></div>
        <div className="row wrap"><label>Target 1{n("t1")}</label><label>% closed at T1{n("t1pct", 5)}</label><label>Final target{n("t2")}</label></div>
        <label>Entry timeframe (manage on this one only)
          <select value={f.timeframe} onChange={(e) => setF({ ...f, timeframe: e.target.value })}><option value="1d">Daily</option><option value="4h">4H</option><option value="1h">1H</option></select></label>
        <label>Stop management<select value={f.mode} onChange={(e) => setF({ ...f, mode: e.target.value as Mode })}>
          {Object.entries(MODES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        {f.mode === "breakeven_after_bos" && <label title="Blank = the first BOS in favour on the entry timeframe">Breakeven after a close above{n("beLevel", 0.05, true)}</label>}
        <h3>Early exits (pre-written only)</h3>
        <label title="Exit if a candle closes below this level (the zone's far edge)">Close below zone at{n("zone", 0.05, true)}</label>
        <label className="check"><input type="checkbox" checked={f.choch} onChange={() => setF({ ...f, choch: !f.choch })} /> Opposing CHoCH on the entry timeframe</label>
        <label title="RBI policy, Budget, results days: YYYY-MM-DD, comma separated. Exit at the close before one.">Scheduled events<input placeholder="2027-02-01, 2027-02-06" value={f.news} onChange={(e) => setF({ ...f, news: e.target.value })} /></label>
        <div className="row wrap"><label>Time stop (candles){n("timeStop", 1)}</label><label>…unless reached (R){n("progress", 0.25)}</label></div>
        <h3>Setup quality (video 23 tilt checks)</h3>
        <div className="row wrap">
          <label title="From the confluence scorer. C or D counts as a tilt sign.">Setup grade<select value={f.grade} onChange={(e) => setF({ ...f, grade: e.target.value })}>
            <option value="">none</option>{["A", "B", "C", "D"].map((g) => <option key={g}>{g}</option>)}</select></label>
          <label title="The level that proves the idea wrong. No grade and no level = no clear level (a tilt sign).">Invalidation level{n("invalidation", 0.05, true)}</label>
        </div>
        <label className="check"><input type="checkbox" checked={f.checklist} onChange={() => setF({ ...f, checklist: !f.checklist })} /> I went through the pre-trade checklist (Risk tab)</label>
        <div className="row wrap" title="Video 24: low and high of the impulse leg that broke structure (Chart analysis → Premium vs discount). With both set, the risk gate refuses a buy above the 50% line.">
          <label>Impulse range low{n("rangeLow", 0.05, true)}</label><label>Impulse range high{n("rangeHigh", 0.05, true)}</label>
          <label title="Video 26: a mitigation block (no sweep before the break) is capped at half risk by the gate.">Zone type<select value={f.zoneKind} onChange={(e) => setF({ ...f, zoneKind: e.target.value })}>
            <option value="">other</option><option value="breaker">breaker block</option><option value="mitigation">mitigation block</option></select></label>
          <label title="Video 25: the obvious low in front of your zone. The gate refuses a buy at or above it (not swept yet).">Inducement level{n("inducement", 0.05, true)}</label>
        </div>
        <div className="row wrap" title="Video 28: the key level this trade is built on and its verdict from the chart (Chart analysis → Sweep or real breakout?).">
          <label>Key-level break
            <select value={f.breakSide} onChange={(e) => setF({ ...f, breakSide: e.target.value as typeof f.breakSide })}>
              <option value="">(none)</option><option value="up">Above a high (resistance)</option><option value="down">Below a low (support)</option>
            </select></label>
          <label>Verdict
            <select value={f.breakVerdict} onChange={(e) => setF({ ...f, breakVerdict: e.target.value as typeof f.breakVerdict })}>
              <option value="">(none)</option><option value="breakout">Real breakout (acceptance)</option><option value="sweep">Sweep (rejection)</option>
              <option value="mixed">Mixed</option><option value="developing">Still developing</option>
            </select></label>
        </div>
        {f.breakVerdict && (() => {
          const bad = f.breakVerdict === "mixed" || f.breakVerdict === "developing" || (f.breakSide === "up" && f.breakVerdict === "sweep") || (f.breakSide === "down" && f.breakVerdict === "breakout");
          return <p className={`small ${bad ? "down" : "up"}`}>{bad ? "The risk gate will refuse this buy: " + (f.breakVerdict === "mixed" ? "mixed break, pass." : f.breakVerdict === "developing" ? "wait for the follow-through candles." : f.breakSide === "up" ? "a swept high is a reason not to buy." : "don't fade a real breakdown.")
            : f.breakVerdict === "breakout" ? "Buy the retest that holds, not the breakout candle." : "Buy after the CHoCH, on the pullback into the FVG."}</p>;
        })()}
        <div className="row wrap" title="Video 29 (Power of 3): the week's open and the manipulation low (Chart analysis → Power of 3). The gate refuses a buy above the open, or a stop that isn't below the manipulation low.">
          <label>Week / day open{n("periodOpen", 0.05, true)}</label><label>Manipulation low{n("manipLow", 0.05, true)}</label>
        </div>
        {f.periodOpen !== "" && <p className={`small ${f.entry < f.periodOpen ? "up" : "down"}`}>{f.entry < f.periodOpen ? "Entry below the open: in the manipulation zone." : "Entry above the open: the gate will refuse the buy."}{f.manipLow !== "" && f.stop >= f.manipLow ? " The stop must be below the manipulation low." : ""}</p>}
        <div className="row wrap" title="Video 30 (OTE): the qualifying leg wick to wick (Chart analysis → OTE). The gate refuses a buy above its 62% level, or a stop that isn't beyond the origin.">
          <label>OTE leg origin (sweep low){n("oteOrigin", 0.05, true)}</label><label>OTE leg high{n("oteExtreme", 0.05, true)}</label>
          <label>Entry method
            <select value={f.entryMethod} onChange={(e) => setF({ ...f, entryMethod: e.target.value as typeof f.entryMethod })}>
              <option value="">(none)</option><option value="limit">Limit at 70.5%</option><option value="confirm">CHoCH inside the zone</option>
            </select></label>
        </div>
        {f.oteOrigin !== "" && f.oteExtreme !== "" && f.oteExtreme > f.oteOrigin && (() => {
          const span = f.oteExtreme - f.oteOrigin, z62 = f.oteExtreme - span * 0.62, z705 = f.oteExtreme - span * 0.705, z79 = f.oteExtreme - span * 0.79;
          const bad = f.entry > z62 ? "Entry above the 62% level: the gate will refuse the buy (chasing)." : f.stop >= f.oteOrigin ? "The stop must be below the origin, not inside the leg." : "";
          return <p className={`small ${bad ? "down" : "up"}`}>Zone {money(z79)}–{money(z62)}, 70.5% = {money(z705)}. {bad || `Entry at ${((f.oteExtreme - f.entry) / span * 100).toFixed(0)}% of the leg, stop beyond the origin.`}</p>;
        })()}
        <div className="row wrap" title="Video 31: the 7-stage entry model. Copy the stage result and rules version from Chart analysis → 7-stage entry model. The gate refuses anything short of 7/7.">
          <label className="check"><input type="checkbox" checked={f.sevenStage} onChange={(e) => setF({ ...f, sevenStage: e.target.checked })} /> 7-stage model</label>
          {f.sevenStage && <>
            <label>Stages passed{n("stagesPassed", 1, true)}</label>
            <label>First failed stage
              <select value={f.firstFailed} onChange={(e) => setF({ ...f, firstFailed: e.target.value })}>
                <option value="">(none)</option>{["bias", "levels", "time", "trap", "confirmation", "entry", "risk"].map((x) => <option key={x}>{x}</option>)}
              </select></label>
            <label>Rules version<input value={f.rulesVersion} onChange={(e) => setF({ ...f, rulesVersion: e.target.value.trim() })} placeholder="e.g. 61abf857" /></label>
          </>}
        </div>
        {f.sevenStage && <p className={`small ${f.stagesPassed === 7 && f.rulesVersion ? "up" : "down"}`}>{f.stagesPassed === 7 && f.rulesVersion ? "All 7 stages: the stage record goes on the journal row. Live rollout risk applies until live results match the backtest." : "The risk gate will refuse this buy until all 7 stages pass and the rules version is filled in."}</p>}
        {f.rangeLow !== "" && f.rangeHigh !== "" && f.rangeHigh > f.rangeLow && (() => {
          const pos = ((f.entry - f.rangeLow) / (f.rangeHigh - f.rangeLow)) * 100;
          return <p className={`small ${pos < 50 ? "up" : "down"}`}>Entry at {pos.toFixed(0)}% of the range: {pos < 50 ? "discount" : pos > 50 ? "premium (the gate will refuse the buy)" : "equilibrium"}. 50% = {money((f.rangeLow + f.rangeHigh) / 2)}.</p>;
        })()}
        <label>Why this trade<input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder="e.g. sweep below swing low inside demand" /></label>
        <button className="primary" onClick={save}>Save plan</button>
        {msg && <p className="small">{msg}</p>}
        <p className="muted small">Feelings are never an exit: nervousness, two red candles, wanting quick cash.</p>
      </section>

      <div className="stack">
        <section className="card">
          <h2>Plans</h2>
          {plans.length === 0 ? <p className="muted">No plans yet.</p> : (
            <table>
              <thead><tr><th>Plan</th><th>Symbol</th><th>Status</th><th className="num">Entry</th><th className="num">Stop</th><th>Targets</th><th>Management</th><th>Move stop</th></tr></thead>
              <tbody>{plans.map((p) => {
                const a = amendFor[p.id] ?? { stop: "", tf: p.rules.timeframe, bos: false };
                const res = amendRes[p.id];
                return (
                  <tr key={p.id}>
                    <td>{p.id}</td><td>{p.symbol}</td><td>{p.status}{p.locked ? " 🔒" : ""}</td>
                    <td className="num">{money(p.entry)}</td><td className="num">{money(p.stop)}</td>
                    <td className="small">{p.targets.map((t) => `${money(t.price)}${p.targets.length > 1 ? ` (${t.close_pct}%)` : ""}`).join(" → ")}</td>
                    <td className="small">{MODES[p.rules.stop_mode as Mode]} · {p.rules.timeframe} · time stop {p.rules.time_stop_candles}</td>
                    <td className="small">{p.status !== "closed" && <div className="row">
                      <input style={{ width: 80 }} type="number" placeholder="stop" value={a.stop} onChange={(e) => setAmendFor({ ...amendFor, [p.id]: { ...a, stop: e.target.value } })} />
                      <select value={a.tf} onChange={(e) => setAmendFor({ ...amendFor, [p.id]: { ...a, tf: e.target.value } })}>{["1d", "4h", "1h", "15m", "5m"].map((t) => <option key={t}>{t}</option>)}</select>
                      <label className="check" title="A BOS in favour has printed on the entry timeframe"><input type="checkbox" checked={a.bos} onChange={() => setAmendFor({ ...amendFor, [p.id]: { ...a, bos: !a.bos } })} />BOS</label>
                      <button className="link" onClick={async () => {
                        const v = Number(a.stop); if (!v) return;
                        try { const out = await api.amendPlan(p.id, { stop: v, timeframe: a.tf, bos_confirmed: a.bos }); setAmendRes({ ...amendRes, [p.id]: out }); await load(); } catch (e) { setMsg((e as Error).message); }
                      }}>Apply</button></div>}
                      {res && [...res.errors.map((x) => <div key={x} className="down">✗ {x}</div>), ...res.warnings.map((x) => <div key={x} className="down">⚠ {x}</div>)]}
                    </td>
                  </tr>
                );
              })}</tbody>
            </table>
          )}
        </section>

        <section className="card">
          <h2>The video's example in INR</h2>
          <p className="muted small">₹10,00,000 account, 1% = ₹10,000. Entry ₹6,400, stop ₹6,320 → 125 shares. T1 ₹6,480 (+1R, 50% = 62 whole shares), T2 ₹6,640 (+3R). Breakeven only after a close above ₹6,520; exit on a close below the zone (₹6,330). Shown at 100% max position, as in the video.</p>
          <div className="row top wrap">
            {(["A", "B"] as const).map((c) => ex[c] && (
              <div key={c} style={{ flex: 1, minWidth: 320 }}>
                <h3>Outcome {c}: <span className={tone(ex[c].lifecycle.result_r)}>{r(ex[c].lifecycle.result_r)}</span> <span className="muted small">(₹{Math.round(ex[c].lifecycle.pnl).toLocaleString("en-IN")}, {ex[c].lifecycle.exit_reason})</span></h3>
                <table>
                  <thead><tr><th>Candle</th><th>Step</th><th className="num">Price</th><th className="num">Shares</th><th className="num">R</th><th>Why</th></tr></thead>
                  <tbody>{ex[c].lifecycle.events.map((e, k) => (
                    <tr key={k}><td>{e.index}</td><td>{e.kind}</td><td className="num">{money(e.price)}</td><td className="num">{e.shares || ""}</td>
                      <td className={`num ${tone(e.r)}`}>{e.r ? r(e.r) : ""}</td><td className="small">{e.detail}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            ))}
          </div>
        </section>

        <section className="card">
          <h2>Partial profits: the trade-off</h2>
          <div className="row wrap">
            <label>% closed early<input type="number" step={5} value={pm.partial_pct} onChange={(e) => setPm({ ...pm, partial_pct: Number(e.target.value) })} /></label>
            <label>At (R)<input type="number" step={0.25} value={pm.partial_at_r} onChange={(e) => setPm({ ...pm, partial_at_r: Number(e.target.value) })} /></label>
            <label>Final target (R)<input type="number" step={0.5} value={pm.target_r} onChange={(e) => setPm({ ...pm, target_r: Number(e.target.value) })} /></label>
          </div>
          <table>
            <thead><tr><th>Case</th><th className="num">Hold full size</th><th className="num">Take {pm.partial_pct}% at {pm.partial_at_r}R</th></tr></thead>
            <tbody>{pc.map((c) => <tr key={c.case}><td>{c.case}</td><td className={`num ${tone(c.full_r)}`}>{r(c.full_r)}</td><td className={`num ${tone(c.partial_r)}`}>{r(c.partial_r)}</td></tr>)}</tbody>
          </table>
          <p className="muted small">Neither is better in general: partials help if your setups often reach 1R and come back; holding helps if they often run. Let your own trade data decide.</p>
        </section>

        <section className="card">
          <h2>Management styles on this chart's setups</h2>
          <div className="row wrap">
            <label>Symbol<input value={st.symbol} onChange={(e) => setSt({ ...st, symbol: e.target.value.toUpperCase() })} /></label>
            <label>Entry timeframe<select value={st.interval} onChange={(e) => setSt({ ...st, interval: e.target.value })}><option value="1d">Daily</option><option value="4h">4H</option></select></label>
            <label>Partial %<input type="number" step={5} value={st.partial_pct} onChange={(e) => setSt({ ...st, partial_pct: Number(e.target.value) })} /></label>
            <label>Time stop<input type="number" value={st.time_stop} onChange={(e) => setSt({ ...st, time_stop: Number(e.target.value) })} /></label>
          </div>
          {sr && <>
            <table>
              <thead><tr><th>Style</th><th className="num">Trades</th><th className="num">Win rate</th><th className="num">Total</th><th className="num">Average</th><th className="num">Max drawdown</th></tr></thead>
              <tbody>{sr.stats.map((s) => (
                <tr key={s.style}><td>{s.style}</td><td className="num">{s.trades}</td><td className="num">{s.win_rate === null ? "–" : `${s.win_rate}%`}</td>
                  <td className={`num ${tone(s.total_r)}`}>{r(s.total_r)}</td><td className="num">{s.avg_r === null ? "–" : r(s.avg_r)}</td><td className="num">{s.max_drawdown_r}R</td></tr>
              ))}</tbody>
            </table>
            {sr.trades.length > 0 && <details><summary className="small">Per setup</summary>
              <table><thead><tr><th>Entry</th><th>Zone</th>{sr.stats.map((s) => <th key={s.style} className="num small">{s.style}</th>)}</tr></thead>
                <tbody>{sr.trades.map((t, i) => (
                  <tr key={`${t.entry_ts}-${i}`}><td>{day(t.entry_ts)}</td><td className="small">{t.zone}</td>
                    {sr.stats.map((s) => <td key={s.style} className={`num ${tone(t.results[s.style] ?? 0)}`} title={t.exits[s.style]}>{t.results[s.style] !== undefined ? r(t.results[s.style]) : "–"}</td>)}</tr>
                ))}</tbody></table></details>}
            <p className="muted small">{sr.note} Exits: stop, targets, a close back through the zone, opposing CHoCH and the time stop, all on the {sr.timeframe} structure.</p>
          </>}
        </section>

        <section className="card">
          <h2>Trade journal <span className="muted small">(results, exits and how you felt: videos 21-23)</span></h2>
          {jr && <>
            <p className="muted small">{jr.note}</p>
            {jr.by_style.length > 0 && <div className="stats">{jr.by_style.map((s) => <Stat key={s.style} k={`${s.style} (${s.trades})`} v={r(s.total_r)} cls={tone(s.total_r)} />)}</div>}
            {jr.entries.length === 0 ? <p className="muted">No trades yet.</p> : (
              <div className="scroll-x"><table className="journal">
                <thead><tr><th>Opened</th><th>Plan</th><th>Symbol</th><th>Style</th><th>Exit</th><th className="num">Result</th><th>Before</th><th>During</th><th>After</th><th>Flags</th><th>Tilt check</th></tr></thead>
                <tbody>{jr.entries.map((e) => (
                  <tr key={e.plan_id}><td>{day(e.opened_at)}</td><td>{e.plan_id}</td><td>{e.symbol}</td><td className="small">{e.style}</td>
                    <td className="small">{e.status === "open" ? "open" : EXITS[e.exit_reason as keyof typeof EXITS] ?? e.exit_reason}</td>
                    <td className={`num ${tone(e.result_r ?? 0)}`}>{e.result_r === null ? "–" : r(e.result_r)}</td>
                    {(["before", "during", "after"] as const).map((ph) => (
                      <td key={ph}><select value={e.emotions[ph] ?? ""} onChange={async (ev) => { await api.setEmotions(e.plan_id, { [ph]: ev.target.value }); load(); }}>
                        <option value="">–</option>{jr.emotions.map((m) => <option key={m}>{m}</option>)}</select></td>
                    ))}
                    <td className="small">{[...e.flags.map((f) => <div key={f.code + f.detail} className="down" title={f.detail}>{f.side === "fear" ? "😨" : "🤑"} {f.title}</div>),
                      ...e.warnings.map((w) => <div key={w} className="down">⚠ {w}</div>),
                      ...(e.entry_model === "seven_stage" ? [<div key="7s" className={e.stages_passed === 7 ? "up" : "down"}>7-stage: {e.stages_passed ?? "–"}/7{e.first_failed_stage ? ` (failed ${e.first_failed_stage})` : ""}{e.rules_version ? `, rules ${e.rules_version}` : ""}</div>] : [])]}</td>
                    <td className="small tiltcell">
                      <select value={e.tag ?? ""} onChange={async (ev) => { await api.markTilt(e.plan_id, { tag: ev.target.value }); load(); }}>
                        <option value="">tag: {e.suggested_tag} (suggested)</option><option value="plan">Plan</option><option value="tilt">Tilt</option></select>
                      {e.tilt_signs.map((x) => <div key={x} className="down">⚠ {x.replace(/_/g, " ")}</div>)}
                      {(["physical_tension", "arguing_with_chart"] as const).map((m) => (
                        <label key={m} className="check"><input type="checkbox" checked={e.tilt_signs.includes(m)} onChange={async () => {
                          const cur = e.tilt_signs.filter((x) => x === "physical_tension" || x === "arguing_with_chart");
                          await api.markTilt(e.plan_id, { manual: cur.includes(m) ? cur.filter((x) => x !== m) : [...cur, m] }); load();
                        }} /> {m.replace(/_/g, " ")}</label>))}
                      <select value="" onChange={async (ev) => { if (!ev.target.value) return; await api.markTilt(e.plan_id, { triggers: [...new Set([...e.triggers, ev.target.value])] }); load(); }}>
                        <option value="">+ trigger…</option>{["missed winner", "stopped by a few points", "outside stress"].map((t) => <option key={t}>{t}</option>)}</select>
                      {e.triggers.length > 0 && <div className="muted">triggers: {e.triggers.join(", ")}</div>}
                      <input placeholder="one sentence: what happened, how you feel" defaultValue={e.emotions.note} onBlur={async (ev) => { if (ev.target.value !== e.emotions.note) { await api.setEmotions(e.plan_id, { note: ev.target.value }); load(); } }} />
                    </td></tr>
                ))}</tbody>
              </table></div>
            )}
            <h3>Emotional fingerprint</h3>
            <ul className="checklist">{jr.fingerprint.insights.map((i) => <li key={i}>{i}</li>)}</ul>
            {jr.fingerprint.rows.length > 0 && (
              <table>
                <thead><tr><th>When</th><th>Feeling</th><th className="num">Trades</th><th className="num">Win rate</th><th className="num">Average</th><th className="num">Fear flags</th><th className="num">Greed flags</th></tr></thead>
                <tbody>{jr.fingerprint.rows.map((x) => (
                  <tr key={x.phase + x.emotion}><td>{x.phase}</td><td>{x.emotion}</td><td className="num">{x.trades}</td><td className="num">{x.win_rate}%</td>
                    <td className={`num ${tone(x.avg_r ?? 0)}`}>{x.avg_r === null ? "–" : r(x.avg_r)}</td><td className="num">{x.fear_flags}</td><td className="num">{x.greed_flags}</td></tr>
                ))}</tbody>
              </table>
            )}
          </>}
        </section>
      </div>
    </div>
  );
}
