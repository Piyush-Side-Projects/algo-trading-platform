import { useEffect, useState } from "react";
import { api } from "./api";
import { useShowMoney } from "./format";
import type { Health } from "./types";
import Dashboard from "./pages/Dashboard";
import Analysis from "./pages/Analysis";
import Mtf from "./pages/Mtf";
import Backtest from "./pages/Backtest";
import Orders from "./pages/Orders";
import Risk from "./pages/Risk";
import TradeManagement from "./pages/TradeManagement";
import Psychology from "./pages/Psychology";

const TABS = { dashboard: "Market", analysis: "Chart analysis", mtf: "Multi-timeframe", backtest: "Backtest", risk: "Risk", manage: "Trade management", psych: "Psychology", orders: "Orders" } as const;
type Tab = keyof typeof TABS;

export default function App() {
  const [tab, setTab] = useState<Tab>("dashboard");
  const [health, setHealth] = useState<Health | null>(null);
  const [down, setDown] = useState(false);
  const [showMoney, setShowMoney] = useShowMoney();

  useEffect(() => {
    api.health().then(setHealth).catch(() => setDown(true));
  }, []);

  return (
    <div className="app">
      <header>
        <div className="brand">Algo Trading Platform</div>
        <nav>
          {(Object.keys(TABS) as Tab[]).map((t) => (
            <button key={t} className={t === tab ? "active" : ""} onClick={() => setTab(t)}>{TABS[t]}</button>
          ))}
        </nav>
        <div className="status">
          {down ? <span className="badge down">Backend offline</span>
            : health && <>
              <button className="badge" title="Video 22: think in R, not money. Live rupee P&L is hidden by default." onClick={() => setShowMoney(!showMoney)}>₹ P&L: {showMoney ? "shown" : "hidden"}</button>
              <span className="badge">data: {health.data_provider}</span>
              <span className={`badge ${health.live_trading ? "down" : "up"}`}>{health.live_trading ? "LIVE" : "NO LIVE ORDERS"}</span>
            </>}
        </div>
      </header>
      <main>
        {down && <div className="card error">Can't reach the backend. Start it with <code>uvicorn app.main:app --reload</code> in <code>backend/</code>.</div>}
        {tab === "dashboard" && <Dashboard />}
        {tab === "analysis" && <Analysis />}
        {tab === "mtf" && <Mtf />}
        {tab === "backtest" && <Backtest />}
        {tab === "risk" && <Risk />}
        {tab === "manage" && <TradeManagement />}
        {tab === "psych" && <Psychology />}
        {tab === "orders" && <Orders />}
      </main>
    </div>
  );
}
