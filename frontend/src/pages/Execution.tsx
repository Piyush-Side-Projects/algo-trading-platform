// Video 27: order book, order types and slippage. What a market order really pays, whether a limit fits, where the
// stop really fills, where the crowd's stops sit, and the thin periods. Depth is simulated until a broker feed is wired.
import { useEffect, useState } from "react";
import { api } from "../api";
import { money } from "../format";
import type { BookFill, ExecCheckResult, ExecExample, ExecParams, OrderBook, Side } from "../types";
import { Stat } from "./Dashboard";

const CHECK_LABEL: Record<string, string> = {
  spread: "1. Check the spread first",
  limit_for_planned: "2. Limit orders for planned entries",
  clusters_mapped: "3. Map the obvious stop clusters",
  stop_beyond_crowd: "4. Stop beyond the crowd, size down",
  thin_hours: "5. Respect thin and news periods",
};

function Ladder({ book, fill }: { book: OrderBook; fill: BookFill | null }) {
  const taken = new Map((fill?.levels ?? []).map((l) => [l.price, l.qty]));
  const max = Math.max(...book.asks.map((l) => l.qty), ...book.bids.map((l) => l.qty), 1);
  const row = (p: number, q: number, side: "ask" | "bid") => (
    <tr key={`${side}${p}`}>
      <td className={`num ${side === "ask" ? "down" : "up"}`}>{money(p)}</td>
      <td className="num">{q.toLocaleString("en-IN")}</td>
      <td style={{ width: 160 }}><div style={{ height: 8, borderRadius: 4, width: `${(q / max) * 100}%`, background: side === "ask" ? "var(--down)" : "var(--up)", opacity: 0.6 }} /></td>
      <td className="small">{taken.has(p) ? `market order takes ${taken.get(p)!.toLocaleString("en-IN")}` : ""}</td>
    </tr>
  );
  return (
    <table className="small">
      <thead><tr><th className="num">Price</th><th className="num">Qty</th><th /><th /></tr></thead>
      <tbody>
        {[...book.asks].reverse().map((l) => row(l.price, l.qty, "ask"))}
        <tr><td colSpan={4} className="muted">Last traded {money(book.last)} · spread {book.asks.length && book.bids.length ? money(book.asks[0].price - book.bids[0].price) : "–"}</td></tr>
        {book.bids.map((l) => row(l.price, l.qty, "bid"))}
      </tbody>
    </table>
  );
}

export default function Execution({ symbol }: { symbol: string }) {
  const [side, setSide] = useState<Side>("BUY");
  const [qty, setQty] = useState(500);
  const [entry, setEntry] = useState("");
  const [stop, setStop] = useState("");
  const [depth, setDepth] = useState<"none" | "simulated">("simulated");
  const [thin, setThin] = useState(false);
  const [res, setRes] = useState<ExecCheckResult | null>(null);
  const [err, setErr] = useState("");
  const [params, setParams] = useState<ExecParams | null>(null);
  const [gateDepth, setGateDepth] = useState<"none" | "simulated">("none");
  const [saved, setSaved] = useState("");
  const [ex, setEx] = useState<ExecExample | null>(null);

  useEffect(() => {
    api.execSettings().then(setParams).catch((e) => setErr(e.message));
    api.execStatus().then((s) => setGateDepth(s.gate_depth === "simulated" ? "simulated" : "none")).catch(() => {});
    api.execExample().then(setEx).catch(() => {});
  }, []);

  async function check() {
    try {
      setErr("");
      setRes(await api.execCheck({ symbol, side, quantity: qty, entry: Number(entry) || undefined, stop: Number(stop) || undefined, depth, thin: thin || undefined }));
    } catch (e) { setErr((e as Error).message); }
  }

  const a = res?.advice;
  const num = (k: keyof ExecParams, label: string, step = 0.01) => params && (
    <label key={k}>{label}<input type="number" step={step} value={params[k] as number} onChange={(e) => setParams({ ...params, [k]: Number(e.target.value) })} /></label>
  );
  const flag = (k: keyof ExecParams, label: string) => params && (
    <label key={k} className="row small"><input type="checkbox" style={{ width: "auto" }} checked={params[k] === 1} onChange={(e) => setParams({ ...params, [k]: e.target.checked ? 1 : 0 })} />{label}</label>
  );

  return (
    <div className="grid two">
      <section className="card form">
        <h2>Execution check (video 27)</h2>
        <p className="muted small">The chart shows the last traded price. A market order pays whatever is resting on the other side: it crosses the spread and walks the book. Candles carry no depth, so the book here is simulated around the last price until a broker depth feed (Kite's 5-level depth) is wired.</p>
        <div className="seg wide">
          {(["BUY", "SELL"] as Side[]).map((s) => <button key={s} className={s === side ? `active ${s.toLowerCase()}` : ""} onClick={() => setSide(s)}>{s}</button>)}
        </div>
        <label>Quantity ({symbol})<input type="number" min={1} value={qty} onChange={(e) => setQty(Number(e.target.value))} /></label>
        <label>Planned entry (key level, optional)<input type="number" step={0.05} value={entry} onChange={(e) => setEntry(e.target.value)} /></label>
        <label>Stop (optional)<input type="number" step={0.05} value={stop} onChange={(e) => setStop(e.target.value)} /></label>
        <label>Depth
          <select value={depth} onChange={(e) => setDepth(e.target.value as "none" | "simulated")}><option value="simulated">Simulated book</option><option value="none">None (no depth feed)</option></select>
        </label>
        <label className="row small"><input type="checkbox" style={{ width: "auto" }} checked={thin} onChange={(e) => setThin(e.target.checked)} />Simulate a thin book (open, close or event day)</label>
        <button className="primary" onClick={check}>Check execution</button>
        {err && <p className="error small">{err}</p>}
        {params && (
          <>
            <hr />
            <h3>Risk gate execution rules</h3>
            {flag("spread_rule", "Refuse a market buy when the spread is too wide (needs a depth feed)")}
            {flag("thin_market_rule", "Refuse market buys in the first / last minutes and on event days (off = advise only)")}
            {flag("size_for_slippage", "Size on the stop's expected fill, not its trigger (rupee risk stays at 1R)")}
            {num("max_spread_pct", "Max spread %")}
            {num("open_avoid_minutes", "Avoid after the 9:15 open (minutes)", 1)}
            {num("close_avoid_minutes", "Avoid before the 15:30 close (minutes)", 1)}
            {num("stop_slippage_pct", "Expected SL-M slippage %")}
            {num("gap_slippage_pct", "Gap / event slippage %", 0.1)}
            {num("cluster_band_pct", "Stop cluster band beyond a level %")}
            <label>Event days: results, RBI, Budget (YYYY-MM-DD, comma separated)
              <input value={params.event_dates.join(", ")} onChange={(e) => setParams({ ...params, event_dates: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} /></label>
            <label>Depth feed for the gate
              <select value={gateDepth} onChange={(e) => setGateDepth(e.target.value as "none" | "simulated")}><option value="none">None</option><option value="simulated">Simulated</option></select></label>
            <button onClick={async () => {
              try { setParams(await api.setExecSettings(params, gateDepth)); setSaved("Saved: the gate uses these from the next order."); } catch (e) { setSaved((e as Error).message); }
            }}>Save rules</button>
            {saved && <p className="small muted">{saved}</p>}
          </>
        )}
      </section>
      <section className="card">
        {!a ? <p className="muted">Run a check to see the book, the market order's real price and the advice.</p> : (
          <>
            <div className="stats">
              <Stat k="Use" v={a.recommended === "LIMIT" ? `LIMIT${a.limit_price ? ` @ ${money(a.limit_price)}` : ""}` : "MARKET"} cls={a.recommended === "LIMIT" ? "" : "up"} />
              <Stat k="Period" v={a.period.label} cls={a.period.thin ? "down" : ""} />
              {a.spread_pct !== null && <Stat k="Spread" v={`${money(a.spread!)} (${a.spread_pct.toFixed(3)}%)`} />}
              {a.market_fill?.avg_price && <Stat k="Market order average" v={money(a.market_fill.avg_price)} />}
              {a.market_fill?.slippage !== null && a.market_fill && <Stat k="Slippage" v={`${money(a.market_fill.slippage!)} / share${a.slippage_r !== null ? ` = ${a.slippage_r.toFixed(2)}R` : ""}`} />}
            </div>
            <ul className="checklist">{a.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
            {res!.book && (<><h3>Order book ({res!.book.source})</h3><Ladder book={res!.book} fill={a.market_fill} /></>)}
            {a.stop && (
              <>
                <h3>Stop realism</h3>
                <table className="small"><tbody>
                  <tr><td>Trigger</td><td className="num">{money(a.stop.trigger)}</td><td>1.00R planned ({money(a.stop.planned_risk)} / share)</td></tr>
                  <tr><td>Expected SL-M fill</td><td className="num">{money(a.stop.expected_fill)}</td><td>{a.stop.expected_risk_r.toFixed(2)}R</td></tr>
                  <tr><td>Gap / event day</td><td className="num down">{money(a.stop.worst_fill)}</td><td>{a.stop.worst_risk_r.toFixed(2)}R</td></tr>
                  {a.stop.shares_planned !== null && <tr><td>Shares for 1R</td><td className="num">{a.stop.shares_planned}</td><td>{a.stop.shares_slippage_aware} if sized on the expected fill</td></tr>}
                </tbody></table>
                <p className="muted small">{a.stop.note}</p>
              </>
            )}
            <h3>Stop clusters near price</h3>
            {a.clusters.length === 0 ? <p className="muted small">No untaken liquidity pools on this chart.</p> : (
              <table className="small">
                <thead><tr><th>Where</th><th className="num">Level</th><th className="num">Cluster zone</th><th>Kind</th></tr></thead>
                <tbody>{a.clusters.map((c, i) => (
                  <tr key={i} className={a.cluster && a.cluster.level === c.level ? "down" : ""}>
                    <td>{c.side === "sell_stops" ? "Sell stops below a low" : "Buy stops above a high"}</td><td className="num">{money(c.level)}</td>
                    <td className="num">{money(c.zone_low)}–{money(c.zone_high)}</td><td>{c.kind === "equal" ? `equal ${c.side === "sell_stops" ? "lows" : "highs"} (${c.touches})` : `${c.significance} swing`}</td></tr>
                ))}</tbody>
              </table>
            )}
            <h3>The 5 practical changes</h3>
            <ol className="checklist">{a.checklist.map((c) => (
              <li key={c.key}><b className={c.passed === null ? "muted" : c.passed ? "up" : "down"}>{c.passed === null ? "–" : c.passed ? "✓" : "✗"} {CHECK_LABEL[c.key] ?? c.key}</b>: {c.detail}</li>
            ))}</ol>
          </>
        )}
        {ex && (
          <>
            <hr />
            <h3>Video example: market order into the stop crowd vs patient limit</h3>
            <p className="small muted"><b>Video's original</b> ({ex.original.market}): {ex.original.summary.join(" ")}</p>
            <p className="small"><b>NSE version</b>: {ex.market}, same R, 1R = ₹10,000. Step by step:</p>
            <ol className="checklist small">{ex.steps.map((t) => <li key={t}>{t}</li>)}</ol>
            <table className="small">
              <thead><tr><th>Trader</th><th>Order</th><th className="num">Entry</th><th className="num">Stop</th><th className="num">Target</th><th className="num">Shares</th><th className="num">Result</th></tr></thead>
              <tbody>{ex.rows.map((r) => (
                <tr key={r.trader} title={r.note}><td>{r.trader}</td><td>{r.order}</td><td className="num">{money(r.entry)}</td><td className="num">{money(r.stop)}</td>
                  <td className="num">{money(r.target)}</td><td className="num">{r.shares}{r.shares < r.shares_for_1r ? ` (cap; 1R needs ${r.shares_for_1r.toLocaleString("en-IN")})` : ""}</td>
                  <td className={`num ${r.result_r > 0 ? "up" : "down"}`}>{r.result_r > 0 ? "+" : ""}{r.result_r}R (₹{Math.round(r.result_rupees).toLocaleString("en-IN")})</td></tr>
              ))}</tbody>
            </table>
            <p className="muted small">{ex.note}</p>
            <h3>Slippage: what a market order really pays</h3>
            {([ex.slippage.original, ex.slippage.nse] as const).map((c, i) => (
              <p key={i} className="small"><b>{i === 0 ? "Video's original" : "NSE version"}</b> ({c.market}): {c.note} It takes {c.fill.levels.map((l) => `${l.qty.toLocaleString("en-IN")} @ ${l.price.toLocaleString("en-IN")}`).join(", ")} = average {c.fill.avg_price?.toLocaleString("en-IN")}, {c.fill.slippage?.toFixed(2)} a unit worse than the chart{c.fill.slippage_total ? ` (${c.fill.slippage_total.toLocaleString("en-IN")} in total)` : ""}.</p>
            ))}
          </>
        )}
      </section>
    </div>
  );
}
