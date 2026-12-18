import { useEffect, useState } from "react";
import { api } from "../api";
import PriceChart from "../components/PriceChart";
import { day, money, pct, tone } from "../format";
import type { BacktestResult, StrategyInfo } from "../types";
import { Stat } from "./Dashboard";

export default function Backtest() {
  const [strategies, setStrategies] = useState<StrategyInfo[]>([]);
  const [strategy, setStrategy] = useState("");
  const [params, setParams] = useState<Record<string, number>>({});
  const [symbol, setSymbol] = useState("RELIANCE");
  const [interval, setInterval_] = useState("1d");
  const [bars, setBars] = useState(500);
  const [cash, setCash] = useState(1_000_000);
  const [fraction, setFraction] = useState(1);
  const [cost, setCost] = useState(5);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.strategies().then((s) => { setStrategies(s); if (s.length) pick(s[0]); }).catch((e) => setError(e.message));
  }, []);

  function pick(s: StrategyInfo) {
    setStrategy(s.name);
    setParams(Object.fromEntries(s.params.map((p) => [p.name, p.default])));
  }

  async function run() {
    setBusy(true); setError("");
    try {
      setResult(await api.backtest({ symbol, strategy, params, interval, bars, starting_cash: cash, position_fraction: fraction, cost_bps: cost }));
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  const info = strategies.find((s) => s.name === strategy);
  return (
    <div className="grid two">
      <section className="card form">
        <h2>Backtest</h2>
        <label>Strategy
          <select value={strategy} onChange={(e) => pick(strategies.find((s) => s.name === e.target.value)!)}>
            {strategies.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
          </select>
        </label>
        {info && <p className="muted small">{info.description}</p>}
        {info?.params.map((p) => (
          <label key={p.name}>{p.description || p.name}
            <input type="number" value={params[p.name] ?? p.default} min={p.min} max={p.max} step={p.type === "int" ? 1 : 0.1}
              onChange={(e) => setParams({ ...params, [p.name]: Number(e.target.value) })} />
          </label>
        ))}
        <hr />
        <label>Symbol<input value={symbol} onChange={(e) => setSymbol(e.target.value.toUpperCase())} /></label>
        <label>Interval
          <select value={interval} onChange={(e) => setInterval_(e.target.value)}>
            {["5m", "15m", "1h", "1d"].map((i) => <option key={i}>{i}</option>)}
          </select>
        </label>
        <label>Bars<input type="number" value={bars} min={50} max={5000} onChange={(e) => setBars(Number(e.target.value))} /></label>
        <label>Starting cash<input type="number" value={cash} onChange={(e) => setCash(Number(e.target.value))} /></label>
        <label>Capital per trade (0–1)<input type="number" step={0.05} min={0.05} max={1} value={fraction} onChange={(e) => setFraction(Number(e.target.value))} /></label>
        <label>Costs (bps per side)<input type="number" step={1} min={0} value={cost} onChange={(e) => setCost(Number(e.target.value))} /></label>
        <button className="primary" onClick={run} disabled={busy || !strategy}>{busy ? "Running…" : "Run backtest"}</button>
        {error && <p className="error">{error}</p>}
      </section>
      <section className="card">
        {!result ? <p className="muted">Pick a strategy and run a backtest to see the equity curve and trades.</p> : <>
          <div className="stats">
            <Stat k="Final equity" v={money(result.final_equity)} />
            <Stat k="Return" v={pct(result.total_return_pct)} cls={tone(result.total_return_pct)} />
            <Stat k="Max drawdown" v={`${result.max_drawdown_pct.toFixed(2)}%`} cls="down" />
            <Stat k="Win rate" v={`${result.win_rate_pct.toFixed(1)}%`} />
            <Stat k="Trades" v={String(result.trades.length)} />
          </div>
          <h3>Equity curve</h3>
          <PriceChart data={result.equity_curve.map((p) => ({ ts: p.ts, value: p.equity }))} label="Equity" color="#22c55e" height={260} />
          <h3>Trades</h3>
          <div className="scroll">
            <table>
              <thead><tr><th>Entry</th><th className="num">Price</th><th>Exit</th><th className="num">Price</th><th className="num">Qty</th><th className="num">P&amp;L</th></tr></thead>
              <tbody>
                {result.trades.map((t, i) => (
                  <tr key={i}>
                    <td>{day(t.entry_ts)}</td><td className="num">{money(t.entry_price)}</td>
                    <td>{t.exit_ts ? day(t.exit_ts) : <span className="muted">open</span>}</td>
                    <td className="num">{t.exit_price != null ? money(t.exit_price) : "–"}</td>
                    <td className="num">{t.quantity}</td>
                    <td className={`num ${tone(t.pnl ?? 0)}`}>{t.pnl != null ? money(t.pnl) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>}
      </section>
    </div>
  );
}
