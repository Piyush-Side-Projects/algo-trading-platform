import { useEffect, useState } from "react";
import { api } from "../api";
import PriceChart from "../components/PriceChart";
import { money, pct, tone } from "../format";
import type { Candle, Quote } from "../types";

const INTERVALS = ["5m", "15m", "1h", "1d"];

export default function Dashboard() {
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [symbol, setSymbol] = useState<string>("");
  const [interval, setInterval_] = useState("1d");
  const [candles, setCandles] = useState<Candle[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    api.watchlist().then((q) => { setQuotes(q); if (q.length) setSymbol(q[0].symbol); }).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    if (symbol) api.history(symbol, interval, 250).then(setCandles).catch((e) => setError(e.message));
  }, [symbol, interval]);

  const last = candles.at(-1);
  return (
    <div className="grid two">
      <section className="card">
        <h2>Watchlist</h2>
        {error && <p className="error">{error}</p>}
        <table>
          <thead><tr><th>Symbol</th><th className="num">LTP</th><th className="num">Change</th></tr></thead>
          <tbody>
            {quotes.map((q) => (
              <tr key={q.symbol} className={q.symbol === symbol ? "selected" : ""} onClick={() => setSymbol(q.symbol)}>
                <td>{q.symbol}</td>
                <td className="num">{money(q.ltp)}</td>
                <td className={`num ${tone(q.change)}`}>{pct(q.change_pct)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">Prices are simulated until a real data provider is plugged in.</p>
      </section>
      <section className="card">
        <div className="row spread">
          <h2>{symbol} {last && <span className="muted">{money(last.close)}</span>}</h2>
          <div className="seg">
            {INTERVALS.map((i) => <button key={i} className={i === interval ? "active" : ""} onClick={() => setInterval_(i)}>{i}</button>)}
          </div>
        </div>
        <PriceChart data={candles.map((c) => ({ ts: c.ts, value: c.close }))} label="Close" />
        {last && (
          <div className="stats">
            <Stat k="Open" v={money(last.open)} /><Stat k="High" v={money(last.high)} />
            <Stat k="Low" v={money(last.low)} /><Stat k="Volume" v={last.volume.toLocaleString("en-IN")} />
          </div>
        )}
      </section>
    </div>
  );
}

export function Stat({ k, v, cls = "" }: { k: string; v: string; cls?: string }) {
  return <div className="stat"><div className="muted small">{k}</div><div className={`big ${cls}`}>{v}</div></div>;
}
