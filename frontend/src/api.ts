// Backend calls. Read-only towards Kite: nothing here places, modifies or cancels an order.
import type { AnalysisParamSpecs, MarketPhase, AnalysisResult, Buys, Candle, CheckIn, GateRisk, GuardStatus, Health, Journal, KiteSnapshot, MarketOverview, Multibagger,
  PositionCall, Quote, Report, Strategy, SyncResult, TestResult, TiltInfo } from "./types";

// Reads are retried when the backend is busy or starting (Lambda cold starts and throttling answer 429 / 502-504, or
// the connection drops), so a page load never gives up on the first try. Writes are never retried.
const RETRY_STATUS = new Set([429, 502, 503, 504]);
const RETRY_MS = [700, 1500, 3000, 5000];
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function send(path: string, init?: RequestInit): Promise<Response> {
  const read = !init?.method || init.method === "GET";
  for (let i = 0; ; i++) {
    try {
      const res = await fetch(`/api${path}`, { headers: { "Content-Type": "application/json" }, ...init });
      if (!read || i >= RETRY_MS.length || !RETRY_STATUS.has(res.status)) return res;
    } catch (e) {
      if (!read || i >= RETRY_MS.length) throw e;
    }
    await wait(RETRY_MS[i]);
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await send(path, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${res.status}`);
  }
  return res.json();
}

type Groups = "candle" | "structure" | "choch" | "bos" | "liquidity" | "order_blocks" | "fvg" | "volume" | "sessions" | "order_flow"
  | "supply_demand" | "confluence" | "premium_discount" | "inducement" | "breakers" | "breaks" | "amd" | "ote" | "seven_stage";
export type AnalysisBody = { symbol: string; interval: string; bars: number; htf: string } & Partial<Record<Groups, Record<string, number>>>;

export const api = {
  health: () => req<Health>("/health"),
  watchlist: () => req<Quote[]>("/watchlist"),
  history: (symbol: string, interval = "1d", bars = 250) => req<Candle[]>(`/history/${symbol}?interval=${interval}&bars=${bars}`),
  analysisParams: () => req<AnalysisParamSpecs>("/analysis/params"),
  analysis: (body: AnalysisBody) => req<AnalysisResult>("/analysis", { method: "POST", body: JSON.stringify(body) }),
  gateRisk: () => req<GateRisk>("/risk"),
  setRisk: (params: Record<string, number>) => req<GateRisk>("/risk", { method: "PUT", body: JSON.stringify(params) }),
  guard: () => req<GuardStatus>("/risk/guard"),
  tilt: () => req<TiltInfo>("/risk/tilt"),
  kite: () => req<KiteSnapshot>("/kite"),
  sync: () => req<SyncResult>("/kite/sync", { method: "POST" }),
  checkIns: () => req<CheckIn[]>("/check-ins"),
  answerCheckIn: (id: string, emotion: string, note: string) =>
    req<CheckIn>(`/check-ins/${id}`, { method: "POST", body: JSON.stringify({ emotion, note }) }),
  positionCalls: () => req<PositionCall[]>("/calls/positions"),
  buys: () => req<Buys>("/calls/buys"),
  strategy: () => req<Strategy>("/strategy"),
  journal: () => req<Journal>("/journal"),
  market: () => req<MarketOverview>("/market"),
  report: () => req<Report>("/report"),
  backtest: (months: number, universe: string, amount: number, rules = "") => req<TestResult>(`/backtest?months=${months}&universe=${universe}&amount=${amount}&rules=${rules}`),
  multibagger: () => req<Multibagger>("/multibagger"),
  addMultibagger: (symbol: string) => req<Multibagger>("/multibagger", { method: "POST", body: JSON.stringify({ symbol }) }),
  changeMultibagger: (symbol: string, change: { stage?: string; hand?: string[] }) => req<Multibagger>(`/multibagger/${encodeURIComponent(symbol)}`, { method: "PUT", body: JSON.stringify(change) }),
  reviewedMultibagger: (symbol: string) => req<Multibagger>(`/multibagger/${encodeURIComponent(symbol)}/reviewed`, { method: "POST" }),
  scan: () => req<StoredScan>("/scan"),
  quotes: (symbols: string[]) => req<{ quotes: LiveQuote[] }>(`/quotes?symbols=${encodeURIComponent(symbols.join(","))}`),
  live: (symbol: string, interval: string) => req<LiveCandles>(`/live/${encodeURIComponent(symbol)}?interval=${interval}`),
};

// The evening job's scan (AWS): every universe stock sorted into Opportunity / Radar / Universe ("basing" on scans saved before that list was removed).
export interface StoredScanRow {
  symbol: string; list: "opportunity" | "radar" | "basing" | "universe"; close?: number; change_pct?: number; htf_trend?: string | null;
  passed?: number; reason?: string;
  checks?: { key: string; ok: boolean; text: string }[]; // the live rules, one by one; missing on a scan from before them
  buy?: { rank: number; price: number; stop: number }; // a buy for the next open
  average?: number; beat?: number; // its 50-day average, and the price the next close has to be above
  phase?: MarketPhase; phase_confidence?: "clear" | "early"; phase_reason?: string; phase_higher?: MarketPhase; aggression?: "buyers" | "sellers" | "none";
}
export interface StoredScan {
  as_of: string | null; rows: StoredScanRow[];
  summary?: { left_out?: Record<string, string> } | null; // Multibagger stocks kept out of the Universe, and why
}

// Last price of today (Upstox), and today's candle for the open chart. Read by the chart and the lists, never by a call.
export interface LiveQuote { symbol: string; ltp: number; change_pct: number | null }
export interface LiveCandles { symbol: string; interval: string; candles: Candle[] }
