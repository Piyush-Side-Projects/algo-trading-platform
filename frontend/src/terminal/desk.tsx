// Shared state for the cockpit: symbol and timeframe, the chart's analysis, scanner rows, gate status, Kite account,
// position calls and the new-trade check-ins.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type AnalysisBody, type LiveQuote } from "../api";
import type { AnalysisParamSpecs, AnalysisResult, Buys, CheckIn, GateRisk, GuardStatus, Health, KiteSnapshot, Multibagger,
  PositionCall, Quote, TiltInfo } from "../types";
import { defaults } from "./layers";
import { fromStored, unscanned, withDetail, type ScanRow } from "./scanner";
import { useMarketStatus } from "./market";

// Chart timeframes for the open stock (the scanner always reads 1D): Weekly for structure, Daily for the setup,
// 4H for the entry.
export const TIMEFRAMES = [
  { interval: "1w", label: "1W", title: "Weekly: the bigger trend" },
  { interval: "1d", label: "1D", title: "Daily: where setups and calls are read" },
  { interval: "4h", label: "4H", title: "4 hour: entry timing" },
] as const;
const SCAN_INTERVAL = "1d";
// Chart history: about 2 years of Daily and up to 4 of Weekly (the evening job keeps ~2 years). The scanner's read
// stays on the last 250 Daily bars, the same window the evening scan uses, so the call matches the stored scan.
const BARS: Record<string, number> = { "1w": 200, "1d": 500, "4h": 300 };
const SCAN_BARS = 250;
const SYNC_MS = 60_000; // read new Kite fills once a minute while connected
const NEWS_MS = 300_000;
const LIVE_MS = 15_000; // live prices refresh while the market is open and the app is on screen

type Groups = Omit<AnalysisBody, "symbol" | "interval" | "bars" | "htf">;
function defaultBody(s: AnalysisParamSpecs): Groups {
  return Object.fromEntries(Object.entries(s).map(([k, v]) => [k, defaults(v)])) as Groups;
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
  analysisLoading: boolean;
  scanner: ScanRow[];
  live: Record<string, LiveQuote>; // live last prices by symbol (open positions, the open stock, Radar and Opportunity)
  selectedRow: ScanRow | undefined; // the open stock's scan row; for a stock outside the scan, built from its own Daily analysis
  scanning: boolean; // the scan (stored or local) is still loading
  scanError: string; // the stored scan could not be read; no fallback rows are shown
  retryScan: () => void;
  gate: GateRisk | null;
  tilt: TiltInfo | null;
  guard: GuardStatus | null;
  buys: Buys | null; // the scan's buys for the next open, sized by the backend from the Kite account
  buysFailed: boolean; // the last read of them failed
  kite: KiteSnapshot | null;
  kiteFailed: boolean; // the last read of the Kite account failed, so its balance is not used
  multibagger: Multibagger | null;
  multibaggerFailed: boolean; // the last read of the list failed
  setMultibagger: (m: Multibagger) => void; // the answer of a change to the list
  calls: PositionCall[];
  checkIns: CheckIn[];
  answerCheckIn: (id: string, emotion: string, note: string) => Promise<void>;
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
  const [symbol, setSymbol] = useState(() => new URLSearchParams(location.search).get("symbol") ?? ""); // an alert can open its stock
  const [interval, setInterval] = useState<string>("1d");
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [analysisError, setAnalysisError] = useState("");
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [scanner, setScanner] = useState<ScanRow[]>([]);
  const [gate, setGate] = useState<GateRisk | null>(null);
  const [tilt, setTilt] = useState<TiltInfo | null>(null);
  const [guard, setGuard] = useState<GuardStatus | null>(null);
  const [buys, setBuys] = useState<Buys | null>(null);
  const [buysFailed, setBuysFailed] = useState(false);
  const [kite, setKite] = useState<KiteSnapshot | null>(null);
  const [kiteFailed, setKiteFailed] = useState(false);
  const [multibagger, setMultibagger] = useState<Multibagger | null>(null);
  const [multibaggerFailed, setMultibaggerFailed] = useState(false);
  const [calls, setCalls] = useState<PositionCall[]>([]);
  const [checkIns, setCheckIns] = useState<CheckIn[]>([]);

  useEffect(() => {
    // Only a failed health check means the backend is unreachable; an empty or failing watchlist just leaves the
    // scanner and symbol list empty.
    api.health().then((h) => { setHealth(h); setOffline(false); }).catch(() => setOffline(true));
    api.watchlist().then(setQuotes).catch(() => setQuotes([]));
    api.analysisParams().then(setSpecs).catch(() => {});
  }, []);

  // A failed read drops the balance: no share count is worked out from an old figure.
  const refreshKite = useCallback(() => {
    api.kite().then((k) => { setKite(k); setKiteFailed(false); }).catch(() => {
      setKite((k) => k && { ...k, funds: null, account_value: null });
      setKiteFailed(true);
    });
  }, []);
  useEffect(() => {
    if (!kiteFailed) return;
    const t = window.setInterval(refreshKite, SYNC_MS);
    return () => window.clearInterval(t);
  }, [kiteFailed, refreshKite]);
  // Sized from the balance and, in market hours, the live price: a failed read drops them, so an old share count never stays.
  const refreshBuys = useCallback(() => {
    api.buys().then((b) => { setBuys(b); setBuysFailed(false); }).catch(() => { setBuys(null); setBuysFailed(true); });
  }, []);
  useEffect(() => { const t = window.setInterval(refreshBuys, SYNC_MS); return () => window.clearInterval(t); }, [refreshBuys]);
  // The list and its filings: read again with the account and every 5 minutes (the backend looks for news every 30).
  const refreshMultibagger = useCallback(() => {
    api.multibagger().then((m) => { setMultibagger(m); setMultibaggerFailed(false); }).catch(() => setMultibaggerFailed(true));
  }, []);
  useEffect(() => { const t = window.setInterval(refreshMultibagger, NEWS_MS); return () => window.clearInterval(t); }, [refreshMultibagger]);
  const refreshAccount = useCallback(() => {
    refreshMultibagger();
    api.gateRisk().then(setGate).catch(() => {});
    api.tilt().then(setTilt).catch(() => {});
    api.guard().then(setGuard).catch(() => {});
    refreshKite();
    refreshBuys();
    api.positionCalls().then(setCalls).catch(() => {});
    api.checkIns().then(setCheckIns).catch(() => {});
  }, [refreshKite, refreshBuys, refreshMultibagger]);
  useEffect(() => { refreshAccount(); }, [refreshAccount]);

  // New fills on Kite become trades in the journal (and a check-in) the moment the sync sees them.
  const connected = !!kite?.status.connected;
  useEffect(() => {
    if (!connected) return;
    const tick = () => api.sync().then((r) => {
      if (r.new_fills || r.adopted?.length || r.closed_outside?.length) return refreshAccount();
      setCheckIns(r.check_ins);
      refreshKite(); // free cash also moves without a fill (an open order, money added)
    }).catch(() => {});
    tick();
    const t = window.setInterval(tick, SYNC_MS);
    return () => window.clearInterval(t);
  }, [connected, refreshAccount, refreshKite]);

  const answerCheckIn = useCallback(async (id: string, emotion: string, note: string) => {
    await api.answerCheckIn(id, emotion, note);
    setCheckIns((c) => c.filter((x) => x.id !== id));
    refreshAccount();
  }, [refreshAccount]);

  const body = useMemo(() => (specs ? defaultBody(specs) : null), [specs]);

  // Chart analysis for the selected symbol and timeframe.
  useEffect(() => {
    if (!symbol || !body) return;
    let live = true;
    setAnalysisLoading(true);
    api.analysis({ ...body, symbol, interval, bars: BARS[interval] ?? 250, htf: "auto" })
      .then((d) => { if (live) { setAnalysis(d); setAnalysisError(""); } })
      .catch((e) => { if (live) { setAnalysis(null); setAnalysisError(e.message); } })
      .finally(() => live && setAnalysisLoading(false));
    return () => { live = false; };
  }, [symbol, interval, body]);

  // Scanner: the evening job's stored scan of the whole universe. A local run without one lists the watchlist, without calls.
  // While the scan loads, or if it can't be read, the rail shows a loader or an error, so nothing appears and then changes
  // under you.
  const [stored, setStored] = useState<ScanRow[] | null>(null);
  const [scanError, setScanError] = useState("");
  const [scanTry, setScanTry] = useState(0);
  const [local, setLocal] = useState(false); // backend has never stored a scan (local run)
  const retryScan = useCallback(() => setScanTry((n) => n + 1), []);
  useEffect(() => {
    let live = true;
    setScanError("");
    setStored(null);
    api.scan().then((s) => {
      if (!live) return;
      const rows = s.rows.map(fromStored);
      setLocal(!s.as_of && !rows.length);
      setStored(rows);
      if (rows.length) setSymbol((cur) => cur || (rows.find((r) => r.buy?.rank === 1) ?? rows.find((r) => r.list === "radar") ?? rows[0]).symbol);
    }).catch((e) => live && setScanError(e.message || "Scan unavailable"));
    return () => { live = false; };
  }, [scanTry]);
  useEffect(() => {
    if (local && quotes.length) setSymbol((s) => s || quotes[0].symbol);
  }, [local, quotes]);
  useEffect(() => {
    if (local) setStored(quotes.map((q) => unscanned(q.symbol, q.ltp, q.change_pct, "No evening scan is stored yet.")));
  }, [local, quotes]);
  // Stored rows carry the call; the open stock's chart reading comes from its Daily analysis.
  useEffect(() => {
    if (!stored?.length) return;
    if (!symbol || !body) { setScanner(stored); return; }
    let live = true;
    setScanner(stored);
    api.analysis({ ...body, symbol, interval: SCAN_INTERVAL, bars: SCAN_BARS, htf: "auto" })
      .then((d) => { if (live) setScanner(stored.map((r) => (r.symbol === symbol ? withDetail(r, d) : r))); })
      .catch(() => {});
    return () => { live = false; };
  }, [stored, symbol, body]);

  // An open position outside the scan (a small cap, under the liquidity filters) has no call, only its chart reading; the
  // backend loads its bars on demand.
  const inScan = scanner.some((r) => r.symbol === symbol);
  const [extra, setExtra] = useState<ScanRow | null>(null);
  useEffect(() => {
    if (!symbol || !body || inScan) { setExtra(null); return; }
    let live = true;
    api.analysis({ ...body, symbol, interval: SCAN_INTERVAL, bars: SCAN_BARS, htf: "auto" })
      .then((d) => {
        if (!live || !d.candles.length) return;
        const last = d.candles[d.candles.length - 1], prev = d.candles[d.candles.length - 2];
        setExtra(withDetail(unscanned(symbol, last.close, prev ? ((last.close - prev.close) / prev.close) * 100 : 0, "Not one of the scanned stocks, so there is no call for it."), d));
      })
      .catch(() => live && setExtra(null));
    return () => { live = false; };
  }, [symbol, body, inScan]);
  const selectedBase = scanner.find((r) => r.symbol === symbol) ?? (extra?.symbol === symbol ? extra : undefined);

  // Live prices: while the market is open and the tab is visible, the last price of what's on screen refreshes every
  // 15 seconds. Candles and calls still come from the evening scan; only LTP and change move.
  const market = useMarketStatus();
  const [live, setLive] = useState<Record<string, LiveQuote>>({});
  const watched = useMemo(() => [...new Set([symbol, ...calls.map((c) => c.symbol),
    ...(multibagger?.rows ?? []).filter((r) => r.stage === "watching").map((r) => r.symbol),
    ...scanner.filter((r) => r.list !== "universe").map((r) => r.symbol)].filter(Boolean))].sort().join(","), [symbol, calls, scanner, multibagger]);
  useEffect(() => {
    if (market.phase !== "open" || !watched || offline) return;
    let stop = false;
    const tick = () => {
      if (document.visibilityState !== "visible") return;
      api.quotes(watched.split(",")).then((r) => {
        if (!stop) setLive((m) => ({ ...m, ...Object.fromEntries(r.quotes.map((q) => [q.symbol, q])) }));
      }).catch(() => {});
    };
    tick();
    const t = window.setInterval(tick, LIVE_MS);
    document.addEventListener("visibilitychange", tick);
    return () => { stop = true; window.clearInterval(t); document.removeEventListener("visibilitychange", tick); };
  }, [market.phase, watched, offline]);
  const withLive = useCallback((r: ScanRow): ScanRow => {
    const q = live[r.symbol];
    return q ? { ...r, ltp: q.ltp, changePct: q.change_pct ?? r.changePct } : r;
  }, [live]);
  const liveScanner = useMemo(() => scanner.map(withLive), [scanner, withLive]);
  const selectedRow = selectedBase && withLive(selectedBase);

  const value: Desk = {
    health, offline, quotes, symbol, setSymbol, interval, setInterval, analysis, analysisError, analysisLoading, scanner: liveScanner, live, selectedRow,
    scanning: (stored === null && !scanError && !offline), scanError, retryScan,
    gate, tilt, guard, buys, buysFailed, kite, kiteFailed, multibagger, multibaggerFailed, setMultibagger, calls, checkIns, answerCheckIn, refreshAccount,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
