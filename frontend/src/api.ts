// Backend calls. Read-only towards Kite: nothing here places, modifies or cancels an order.
import type { AnalysisParamSpecs, MarketPhase, AnalysisResult, Buys, Candle, CheckIn, GateRisk, GuardStatus, Health, Journal, KiteSnapshot, MarketOverview, Multibagger,
  PositionCall, Quote, Report, SyncResult, TestResult, TiltInfo } from "./types";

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
  journal: () => req<Journal>("/journal"),
  market: () => req<MarketOverview>("/market"),
  report: () => req<Report>("/report"),
  backtest: (months: number, universe: string, amount: number, rules = "") => req<TestResult>(`/backtest?months=${months}&universe=${universe}&amount=${amount}&rules=${rules}`),
  multibagger: () => req<Multibagger>("/multibagger"),
  changeMultibagger: (symbol: string, change: { stage?: string; hand?: string[] }) => req<Multibagger>(`/multibagger/${encodeURIComponent(symbol)}`, { method: "PUT", body: JSON.stringify(change) }),
  reviewedMultibagger: (symbol: string) => req<Multibagger>(`/multibagger/${encodeURIComponent(symbol)}/reviewed`, { method: "POST" }),
  scan: () => req<StoredScan>("/scan"),
  tickCheck: (symbol: string, key: string, on: boolean) => req<StoredScan>(`/scan/${encodeURIComponent(symbol)}/check`, { method: "PUT", body: JSON.stringify({ key, on }) }),
  resumeBuys: () => req<{ peak: number }>("/calls/resume", { method: "POST" }),
  quotes: (symbols: string[]) => req<{ quotes: LiveQuote[] }>(`/quotes?symbols=${encodeURIComponent(symbols.join(","))}`),
  live: (symbol: string, interval: string) => req<LiveCandles>(`/live/${encodeURIComponent(symbol)}?interval=${interval}`),
};

// The evening job's scan (AWS): every stock that passes the numbers on its list, and "own" = held, or on the older Multibagger list.
export interface PickCheck { key: string; ok: boolean | null; text: string; link?: string | null; look?: string; by?: "you"; sites?: { site: string; state: "blocked" | "failed" }[] } // ok null = open: not answered yet, never a pass; sites = where the app looked and got nothing
// How the companies of its theme do (backend app/picks/themes.py): context, never a condition. six = the middle price change in 6 months.
export interface ThemeTrend { companies: number; growing: number; six: number | null; pe: number }
export interface SpeedSign { key: string; on: boolean; text: string; limit: string }
export interface StoredScanRow {
  symbol: string; list: "opportunity" | "radar" | "universe" | "own"; close?: number; change_pct?: number; name?: string; theme?: string | null;
  reason?: string; notice?: string; // "bonus shares" or "a stock split": a short trade, apart from the company picks
  theme_trend?: ThemeTrend; phase?: MarketPhase; phase_confidence?: "clear" | "early";
  pick?: { value: number; pe: number; year: number; half: number; six: number | null; high: number; average: number | null; over: number | null; strong: boolean; news?: { day: string; text: string } | null };
  signs?: SpeedSign[]; // six signs that the price ran too fast: from three on a lower price is asked first (backend app/picks/timing.py)
  ready?: boolean; open?: number; // the price is ready; company checks not answered yet
  checks?: PickCheck[]; company?: PickCheck[]; wrong_if?: string;
}
export interface StoredScan {
  as_of: string | null; rows: StoredScanRow[];
  summary?: { left_out?: Record<string, string> } | null; // Multibagger stocks kept out, and why
}

// Last price of today (Upstox), and today's candle for the open chart. Read by the chart and the lists, never by a call.
export interface LiveQuote { symbol: string; ltp: number; change_pct: number | null }
export interface LiveCandles { symbol: string; interval: string; candles: Candle[] }
