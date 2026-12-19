import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { money, tone, useShowMoney } from "../format";
import type { Funds, LossStatus, Order, Position, Side, TradePlan } from "../types";
import { Stat } from "./Dashboard";
import Execution from "./Execution";

export default function Orders() {
  const [funds, setFunds] = useState<Funds | null>(null);
  const [positions, setPositions] = useState<Position[]>([]);
  const [orders, setOrders] = useState<Order[]>([]);
  const [symbol, setSymbol] = useState("RELIANCE");
  const [side, setSide] = useState<Side>("BUY");
  const [qty, setQty] = useState(10);
  const [type, setType] = useState<"MARKET" | "LIMIT">("MARKET");
  const [limit, setLimit] = useState(0);
  const [msg, setMsg] = useState("");
  const [plans, setPlans] = useState<TradePlan[]>([]);
  const [planId, setPlanId] = useState("");
  const [exitReason, setExitReason] = useState("target");
  const [loss, setLoss] = useState<LossStatus | null>(null);
  const [showMoney] = useShowMoney();
  const [raise, setRaise] = useState<Record<string, string>>({});

  const refresh = useCallback(async () => {
    const [f, p, o, r, pl] = await Promise.all([api.funds(), api.positions(), api.orders(), api.gateRisk(), api.plans()]);
    setFunds(f); setPositions(p); setOrders(o); setLoss(r.status); setPlans(pl);
  }, []);

  useEffect(() => { refresh().catch((e) => setMsg(e.message)); }, [refresh]);

  async function submit() {
    try {
      const o = await api.placeOrder({ symbol, side, quantity: qty, order_type: type, limit_price: type === "LIMIT" ? limit : undefined,
        plan_id: side === "BUY" ? planId || undefined : undefined, exit_reason: side === "SELL" ? exitReason : undefined });
      setMsg(`${o.side} ${o.quantity} ${o.symbol}: ${o.status}${o.message ? ` (${o.message})` : ""}`);
      await refresh();
    } catch (e) { setMsg((e as Error).message); }
  }

  return (
    <div className="stack">
    <div className="grid two">
      <section className="card form">
        <h2>Order</h2>
        <p className="muted small">Demo broker (in memory) until the Kite connection is added. Every order passes the risk gate first: a buy needs a written trade plan (structural stop, targets, management), at most 1R of risk and no loss limit hit.</p>
        <label>Symbol<input value={symbol} onChange={(e) => setSymbol(e.target.value.toUpperCase())} /></label>
        <div className="seg wide">
          {(["BUY", "SELL"] as Side[]).map((s) => <button key={s} className={s === side ? `active ${s.toLowerCase()}` : ""} onClick={() => setSide(s)}>{s}</button>)}
        </div>
        <label>Quantity<input type="number" min={1} value={qty} onChange={(e) => setQty(Number(e.target.value))} /></label>
        <label>Type
          <select value={type} onChange={(e) => setType(e.target.value as "MARKET" | "LIMIT")}><option>MARKET</option><option>LIMIT</option></select>
        </label>
        {type === "LIMIT" && <label>Limit price<input type="number" step={0.05} value={limit} onChange={(e) => setLimit(Number(e.target.value))} /></label>}
        {side === "BUY" ? (
          <label title="Write it on the Trade management tab first: entry, stop, targets, management rules">Trade plan
            <select value={planId} onChange={(e) => setPlanId(e.target.value)}>
              <option value="">(none: the risk gate will refuse)</option>
              {plans.filter((p) => p.status === "planned" && p.symbol === symbol).map((p) => <option key={p.id} value={p.id}>{p.id}: entry {money(p.entry)}, stop {money(p.stop)}, T {p.targets.map((t) => money(t.price)).join("/")}</option>)}
            </select></label>
        ) : (
          <label>Exit reason (pre-written only)
            <select value={exitReason} onChange={(e) => setExitReason(e.target.value)}>
              <option value="target">Target</option><option value="stop">Stop</option><option value="zone_close">Closed back through the zone</option>
              <option value="opposing_choch">Opposing CHoCH</option><option value="news">Major scheduled event</option><option value="time_stop">Time stop</option>
              <option value="feeling">Other / feeling (flagged)</option>
            </select></label>
        )}
        {loss && <p className={`small ${loss.blocked ? "down" : "muted"}`}>{loss.blocked ? loss.reason : `Loss limits: today ${loss.day_r.toFixed(2)}R of -${loss.daily_limit_r}R, week ${loss.week_r.toFixed(2)}R of -${loss.weekly_limit_r}R.`}</p>}
        <button className={`primary ${side.toLowerCase()}`} onClick={submit}>{side} {symbol}</button>
        {msg && <p className="small">{msg}</p>}
        <hr />
        <button onClick={async () => { await api.reset(); setMsg("Demo account reset"); await refresh(); }}>Reset demo account</button>
      </section>
      <section className="card">
        {funds && (
          <div className="stats">
            <Stat k="Equity" v={money(funds.equity)} /><Stat k="Cash" v={money(funds.cash)} />
            <Stat k="Holdings" v={money(funds.positions_value)} />
            {showMoney ? <Stat k="Realised P&L" v={money(funds.realised_pnl)} cls={tone(funds.realised_pnl)} />
              : loss && <Stat k="Realised today / week" v={`${loss.day_r >= 0 ? "+" : ""}${loss.day_r.toFixed(2)}R / ${loss.week_r >= 0 ? "+" : ""}${loss.week_r.toFixed(2)}R`} cls={tone(loss.day_r)} />}
          </div>
        )}
        <h3>Positions</h3>
        {positions.length === 0 ? <p className="muted">No open positions.</p> : (
          <table>
            <thead><tr><th>Symbol</th><th className="num">Qty</th><th className="num">Avg</th><th className="num">LTP</th><th className="num">P&amp;L</th><th className="num">Stop</th><th className="num">Open R</th><th /></tr></thead>
            <tbody>{positions.map((p) => (
              <tr key={p.symbol}><td>{p.symbol}</td><td className="num">{p.quantity}</td><td className="num">{money(p.avg_price)}</td>
                <td className="num">{money(p.ltp)}</td><td className={`num ${tone(p.pnl)}`}>{showMoney ? money(p.pnl) : "hidden"}</td>
                <td className="num">{p.stop !== null ? money(p.stop) : "–"}</td>
                <td className={`num ${tone(p.open_r ?? 0)}`}>{p.open_r !== null ? `${p.open_r.toFixed(2)}R` : "–"}</td>
                <td className="row">
                  <input type="number" step={0.05} style={{ width: 90 }} placeholder="new stop" value={raise[p.symbol] ?? ""} onChange={(e) => setRaise({ ...raise, [p.symbol]: e.target.value })} />
                  <button className="link" title="Raise the stop (toward profit). It can never be lowered." onClick={async () => {
                    const v = Number(raise[p.symbol]);
                    if (!v) return;
                    try { await api.moveStop(p.symbol, v); setRaise({ ...raise, [p.symbol]: "" }); await refresh(); } catch (e) { setMsg((e as Error).message); }
                  }}>Raise stop</button></td></tr>
            ))}</tbody>
          </table>
        )}
        <h3>Orders</h3>
        {orders.length === 0 ? <p className="muted">No orders yet.</p> : (
          <div className="scroll">
            <table>
              <thead><tr><th>Time</th><th>Symbol</th><th>Side</th><th className="num">Qty</th><th>Type</th><th className="num">Fill</th><th>Status</th><th /></tr></thead>
              <tbody>{orders.map((o) => (
                <tr key={o.id}>
                  <td>{new Date(o.created_at).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })}</td><td>{o.symbol}</td>
                  <td className={o.side === "BUY" ? "up" : "down"}>{o.side}</td><td className="num">{o.quantity}</td>
                  <td>{o.order_type}{o.limit_price ? ` @ ${money(o.limit_price)}` : ""}</td>
                  <td className="num">{o.filled_price ? money(o.filled_price) : "–"}</td>
                  <td title={o.message}><span className={`badge ${o.status.toLowerCase()}`}>{o.status}</span></td>
                  <td>{o.status === "OPEN" && <button className="link" onClick={async () => { await api.cancelOrder(o.id); await refresh(); }}>Cancel</button>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
    <Execution symbol={symbol} />
    </div>
  );
}
