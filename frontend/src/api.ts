// Backend calls. Read-only towards Kite: nothing here places, modifies or cancels an order.
import type { AnalysisParamSpecs, AnalysisResult, Candle, CheckIn, Funds, GateRisk, GuardStatus, Health, Journal, KiteSnapshot,
  ModelStatus, PositionCall, Quote, Report, SyncResult, TiltInfo } from "./types";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { "Content-Type": "application/json" }, ...init });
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
  modelStatus: () => req<ModelStatus>("/risk/model-status"),
  guard: () => req<GuardStatus>("/risk/guard"),
  tilt: () => req<TiltInfo>("/risk/tilt"),
  funds: () => req<Funds>("/account/funds"),
  kite: () => req<KiteSnapshot>("/kite"),
  sync: () => req<SyncResult>("/kite/sync", { method: "POST" }),
  checkIns: () => req<CheckIn[]>("/check-ins"),
  answerCheckIn: (id: string, emotion: string, note: string) =>
    req<CheckIn>(`/check-ins/${id}`, { method: "POST", body: JSON.stringify({ emotion, note }) }),
  positionCalls: () => req<PositionCall[]>("/calls/positions"),
  journal: () => req<Journal>("/journal"),
  report: () => req<Report>("/report"),
  scan: () => req<StoredScan>("/scan"),
};

// The evening job's scan (AWS): every universe stock sorted into Opportunity / Radar / Universe.
export interface StoredScanRow {
  symbol: string; list: "opportunity" | "radar" | "universe"; close?: number; change_pct?: number; htf_trend?: string | null;
  passed?: number; first_failed?: string | null; reason?: string; zone_low?: number; zone_high?: number;
}
export interface StoredScan { as_of: string | null; rows: StoredScanRow[] }
