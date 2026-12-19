import { useEffect, useState } from "react";
import { api } from "./api";
import type { Health } from "./types";
import Dashboard from "./pages/Dashboard";
import Analysis from "./pages/Analysis";
import Mtf from "./pages/Mtf";
import Backtest from "./pages/Backtest";
import PaperTrading from "./pages/PaperTrading";
import Risk from "./pages/Risk";

const TABS = { dashboard: "Market", analysis: "Chart analysis", mtf: "Multi-timeframe", backtest: "Backtest", risk: "Risk", paper: "Paper trading" } as const;
type Tab = keyof typeof TABS;

export default function App() {
  const [tab, setTab] = useState<Tab>("dashboard");
  const [health, setHealth] = useState<Health | null>(null);
  const [down, setDown] = useState(false);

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
              <span className="badge">data: {health.data_provider}</span>
              <span className={`badge ${health.live_trading ? "down" : "up"}`}>{health.live_trading ? "LIVE" : "PAPER ONLY"}</span>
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
        {tab === "paper" && <PaperTrading />}
      </main>
    </div>
  );
}
