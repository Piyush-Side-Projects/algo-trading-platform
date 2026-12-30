// Shared state for the cockpit: symbol and timeframe, the chart's analysis, scanner rows, gate status, Kite account,
// position calls and the new-trade check-ins.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type AnalysisBody, type LiveCandles, type LiveQuote, type StoredScan } from "../api";
import type { AnalysisParamSpecs, AnalysisResult, Buys, Candle, CheckIn, GateRisk, GuardStatus, Health, KiteSnapshot, Multibagger,
  PositionCall, Quote, TiltInfo } from "../types";
import { defaults } from "./layers";
import { fromStored, unscanned, withDetail, type ScanRow } from "./scanner";
import { istDay, useMarketStatus } from "./market";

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
// Today's prices, while the app is on screen. After the close they stand in until the evening scan has the official ones.
const LIVE_MS = 15_000; // last prices, market open
const CANDLE_MS = 60_000; // today's candle of the open chart; its close follows the last price in between
const AFTER_CLOSE_MS = 300_000;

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
  live: Record<string, LiveQuote>; // today's last prices by symbol: every listed stock, positions and the open stock
  liveAt: number | null; // when they were read (ms); null = no live prices now
  liveFailed: boolean; // the last read of them failed
  liveCandles: Candle[]; // today's candle of the open chart (up to two on 4H)
  selectedRow: ScanRow | undefined; // the open stock's scan row; for a stock outside the scan, built from its own Daily analysis
  scanning: boolean; // the scan (stored or local) is still loading
  scanError: string; // the stored scan could not be read; no fallback rows are shown
  retryScan: () => void;
  setScan: (s: StoredScan) => void; // the answer of a tick on an open check
  reloadScan: () => void; // read it again without a loader, after a filing was read
  gate: GateRisk | null;
  tilt: TiltInfo | null;
  guard: GuardStatus | null;
  buys: Buys | null; // the scan's buys for the next session, sized by the backend from the Kite account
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

// Runs `read` now, every `ms` and when the app comes back on screen; never while it is hidden. Returns the clean-up.
function whileVisible(ms: number, read: (alive: () => boolean) => void) {
  let on = true;
  const tick = () => { if (document.visibilityState === "visible") read(() => on); };
  tick();
  const t = window.setInterval(tick, ms);
  document.addEventListener("visibilitychange", tick);
  return () => { on = false; window.clearInterval(t); document.removeEventListener("visibilitychange", tick); };
}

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
  const [asOf, setAsOf] = useState<string | null>(null); // the evening the stored prices are from
  const [leftOut, setLeftOut] = useState<Record<string, string>>({});
  const [local, setLocal] = useState(false); // backend has never stored a scan (local run)
  const retryScan = useCallback(() => setScanTry((n) => n + 1), []);
  const setScan = useCallback((s: StoredScan) => {
    const rows = s.rows.map(fromStored); // best first
    setLocal(!s.as_of && !rows.length);
    setAsOf(s.as_of);
    setLeftOut(s.summary?.left_out ?? {});
    setStored(rows);
    if (rows.length) setSymbol((cur) => cur || rows[0].symbol);
  }, []);
  const reloadScan = useCallback(() => { api.scan().then(setScan).catch(() => {}); }, [setScan]);
  useEffect(() => {
    let live = true;
    setScanError("");
    setStored(null);
    api.scan().then((s) => { if (live) setScan(s); }).catch((e) => live && setScanError(e.message || "Scan unavailable"));
    return () => { live = false; };
  }, [scanTry, setScan]);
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
        setExtra(withDetail(unscanned(symbol, last.close, prev ? ((last.close - prev.close) / prev.close) * 100 : 0, "Its numbers don't pass the Universe, so there is no call for it."), d));
      })
      .catch(() => live && setExtra(null));
    return () => { live = false; };
  }, [symbol, body, inScan]);
  const selectedBase = scanner.find((r) => r.symbol === symbol) ?? (extra?.symbol === symbol ? extra : undefined);

  // The scan also has what he holds and the older Multibagger list. One bought or followed since the evening is added here,
  // so nothing waits a day.
  const listed = useMemo(() => {
    if (!scanner.length) return scanner;
    const have = new Set(scanner.map((r) => r.symbol));
    const held = calls.filter((c) => !have.has(c.symbol)).map((c) => unscanned(c.symbol, c.ltp, 0, "You hold it. The evening scan adds its reading."));
    held.forEach((r) => have.add(r.symbol));
    const followed = (multibagger?.rows ?? []).filter((r) => r.stage === "watching" && !have.has(r.symbol) && !leftOut[r.symbol])
      .map((r) => unscanned(r.symbol, r.price?.close ?? 0, r.price?.change ?? 0, "On your Multibagger list. The evening scan adds its reading."));
    return [...scanner, ...held, ...followed];
  }, [scanner, calls, multibagger, leftOut]);

  const market = useMarketStatus();
  const open = market.phase === "open";
  const wanted = market.traded && !offline && (open || (asOf !== null && asOf < istDay(Date.now())));
  const [live, setLive] = useState<Record<string, LiveQuote>>({});
  const [liveAt, setLiveAt] = useState<number | null>(null);
  const [liveFailed, setLiveFailed] = useState(false);
  const watched = useMemo(() => [...new Set([symbol, ...calls.map((c) => c.symbol),
    ...(multibagger?.rows ?? []).filter((r) => r.stage === "watching").map((r) => r.symbol),
    ...listed.map((r) => r.symbol)].filter(Boolean))].sort().join(","), [symbol, calls, listed, multibagger]);
  useEffect(() => { if (!wanted) { setLive({}); setLiveAt(null); setLiveFailed(false); } }, [wanted]);
  useEffect(() => {
    if (!wanted || !watched) return;
    return whileVisible(open ? LIVE_MS : AFTER_CLOSE_MS, (alive) => api.quotes(watched.split(",")).then((r) => {
      if (!alive()) return;
      setLive((m) => ({ ...m, ...Object.fromEntries(r.quotes.map((q) => [q.symbol, q])) }));
      setLiveFailed(!r.quotes.length);
      if (r.quotes.length) setLiveAt(Date.now());
    }).catch(() => { if (alive()) setLiveFailed(true); }));
  }, [wanted, open, watched]);
  const [today, setToday] = useState<LiveCandles | null>(null);
  useEffect(() => {
    if (!wanted || !symbol) { setToday(null); return; }
    return whileVisible(open ? CANDLE_MS : AFTER_CLOSE_MS, (alive) => api.live(symbol, interval).then((r) => { if (alive()) setToday(r); }).catch(() => {}));
  }, [wanted, open, symbol, interval]);
  const price = live[symbol]?.ltp;
  const liveCandles = useMemo(() => {
    const c = today && today.symbol === symbol && today.interval === interval ? today.candles : [];
    const last = c[c.length - 1];
    if (!last || !open || price === undefined) return c;
    return [...c.slice(0, -1), { ...last, close: price, high: Math.max(last.high, price), low: Math.min(last.low, price) }];
  }, [today, symbol, interval, open, price]);

  const withLive = useCallback((r: ScanRow): ScanRow => {
    const q = live[r.symbol];
    return q ? { ...r, ltp: q.ltp, changePct: q.change_pct ?? r.changePct } : r;
  }, [live]);
  const liveScanner = useMemo(() => listed.map(withLive), [listed, withLive]);
  // Price and profit move with the market; the call itself stays the one of the last evening.
  const liveCalls = useMemo(() => calls.map((c) => {
    const q = live[c.symbol];
    if (!q) return c;
    const risk = c.initial_stop != null ? (c.avg_price - c.initial_stop) * c.entry_quantity : 0;
    return { ...c, ltp: q.ltp, open_r: c.open_r != null && risk > 0 ? ((q.ltp - c.avg_price) * c.quantity) / risk : c.open_r };
  }), [calls, live]);
  const selectedRow = selectedBase && withLive(selectedBase);

  const value: Desk = {
    health, offline, quotes, symbol, setSymbol, interval, setInterval, analysis, analysisError, analysisLoading, scanner: liveScanner, live, liveAt, liveFailed, liveCandles, selectedRow,
    scanning: (stored === null && !scanError && !offline), scanError, retryScan, setScan, reloadScan,
    gate, tilt, guard, buys, buysFailed, kite, kiteFailed, multibagger, multibaggerFailed, setMultibagger, calls: liveCalls, checkIns, answerCheckIn, refreshAccount,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
