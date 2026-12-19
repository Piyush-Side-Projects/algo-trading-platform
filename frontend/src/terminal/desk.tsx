// Shared state for the cockpit: selected symbol and timeframe, the chart's analysis, scanner rows and the gate status.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../api";
import { defaults } from "../pages/Analysis";
import type { AnalysisParamSpecs, AnalysisResult, Funds, GateRisk, Health, ModelStatus, PsychologyResult, Quote, TiltInfo, TradePlan } from "../types";
import { scan, type ScanRow } from "./scanner";

// Swing default (Piyush trades swing): structure on Weekly, setup on Daily, entry on 4H.
export const TIMEFRAMES = [
  { role: "HTF", interval: "1w", label: "1W" },
  { role: "MTF", interval: "1d", label: "1D" },
  { role: "LTF", interval: "4h", label: "4H" },
] as const;
const SCAN_INTERVAL = "1d";
const BARS: Record<string, number> = { "1w": 200, "1d": 250, "4h": 300 };

type Groups = Omit<Parameters<typeof api.analysis>[0], "symbol" | "interval" | "bars" | "htf">;
// Every engine's defaults, keyed as the backend lists them (later engines such as the 7-stage model are picked up too).
function defaultBody(s: AnalysisParamSpecs): Groups {
  return Object.fromEntries(Object.entries(s).filter(([k]) => k !== "mtf").map(([k, v]) => [k, defaults(v)])) as unknown as Groups;
}

interface Desk {
  health: Health | null;
  offline: boolean;
  quotes: Quote[];
  symbol: string;
  setSymbol: (s: string) => void;
  interval: string;
  setInterval: (i: string) => void;
  analysis: AnalysisResult | null;
  analysisError: string;
  scanner: ScanRow[];
  scanning: boolean;
  gate: GateRisk | null;
  tilt: TiltInfo | null;
  psych: PsychologyResult | null;
  plans: TradePlan[];
  funds: Funds | null;
  model: ModelStatus | null; // video 31 rollout: risk allowed now for 7-stage trades
  refreshAccount: () => void;
}

const Ctx = createContext<Desk | null>(null);
export const useDesk = () => {
  const d = useContext(Ctx);
  if (!d) throw new Error("useDesk outside DeskProvider");
  return d;
};

export function DeskProvider({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [specs, setSpecs] = useState<AnalysisParamSpecs | null>(null);
  const [symbol, setSymbol] = useState("");
  const [interval, setInterval] = useState<string>("1d");
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [analysisError, setAnalysisError] = useState("");
  const [scanner, setScanner] = useState<ScanRow[]>([]);
  const [scanning, setScanning] = useState(false);
  const [gate, setGate] = useState<GateRisk | null>(null);
  const [tilt, setTilt] = useState<TiltInfo | null>(null);
  const [psych, setPsych] = useState<PsychologyResult | null>(null);
  const [plans, setPlans] = useState<TradePlan[]>([]);
  const [funds, setFunds] = useState<Funds | null>(null);
  const [model, setModel] = useState<ModelStatus | null>(null);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setOffline(true));
    api.watchlist().then((q) => { setQuotes(q); setSymbol((s) => s || q[0]?.symbol || ""); }).catch(() => setOffline(true));
    api.analysisParams().then(setSpecs).catch(() => {});
  }, []);

  const refreshAccount = useCallback(() => {
    api.gateRisk().then(setGate).catch(() => {});
    api.tilt().then(setTilt).catch(() => {});
    api.psychology().then(setPsych).catch(() => {});
    api.plans().then(setPlans).catch(() => {});
    api.funds().then(setFunds).catch(() => {});
    api.modelStatus().then(setModel).catch(() => {});
  }, []);
  useEffect(() => { refreshAccount(); }, [refreshAccount]);

  const body = useMemo(() => (specs ? defaultBody(specs) : null), [specs]);

  // Chart analysis for the selected symbol and timeframe.
  useEffect(() => {
    if (!symbol || !body) return;
    let live = true;
    api.analysis({ ...body, symbol, interval, bars: BARS[interval] ?? 250, htf: "auto" })
      .then((d) => { if (live) { setAnalysis(d); setAnalysisError(""); } })
      .catch((e) => live && setAnalysisError(e.message));
    return () => { live = false; };
  }, [symbol, interval, body]);

  // Scanner: one Daily analysis per watched symbol, then sorted into Opportunity / Radar / Universe.
  useEffect(() => {
    if (!quotes.length || !body) return;
    let live = true;
    setScanning(true);
    Promise.all(quotes.map((q) => api.analysis({ ...body, symbol: q.symbol, interval: SCAN_INTERVAL, bars: BARS[SCAN_INTERVAL], htf: "auto" })
      .then((d) => scan(q, d)).catch(() => null)))
      .then((rows) => { if (live) setScanner(rows.filter((r): r is ScanRow => r !== null)); })
      .finally(() => live && setScanning(false));
    return () => { live = false; };
  }, [quotes, body]);

  const value: Desk = {
    health, offline, quotes, symbol, setSymbol, interval, setInterval, analysis, analysisError, scanner, scanning,
    gate, tilt, psych, plans, funds, model, refreshAccount,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
