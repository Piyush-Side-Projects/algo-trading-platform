// Scanner lists for the left rail, from the evening job's stored scan (backend app/calls/breakout.py applies the live rules):
// Opportunity = broke out, a buy for the next open, Radar = one step away, Universe = everything watched. Score = checks
// passed, 0-7. The fourth list, Multibagger, is not from this scan (multibagger.ts).
import type { StoredScanRow } from "../api";
import type { AnalysisResult, MarketPhase, PhaseResult } from "../types";
import { readingOf, type Reading } from "./plan";

export type List = "opportunity" | "radar" | "universe";
export const CHECKS = 7;
export interface ScanRow {
  symbol: string;
  ltp: number;
  changePct: number;
  score: number;
  list: List;
  checks: { key: string; ok: boolean; text: string }[];
  reason: string;
  buy: { rank: number; price: number; stop: number } | null;
  average: number | null; // 50-day average
  beat: number | null; // the 20-day high the next close has to be above
  phase: MarketPhase | null; // Daily market phase
  phaseEarly: boolean;
  // the open stock's chart reading, from its own Daily analysis: context, never part of the call
  phaseDetail: PhaseResult | null;
  reading: Reading | null; // its 1-year range, stop distance and the levels around the price
}

const EMPTY = { checks: [], buy: null, average: null, beat: null, phase: null, phaseEarly: false, phaseDetail: null, reading: null };

export function fromStored(r: StoredScanRow): ScanRow {
  const old = !r.checks; // saved before the live rules: its lists meant something else
  return {
    ...EMPTY, symbol: r.symbol, ltp: r.close ?? 0, changePct: r.change_pct ?? 0, score: old ? 0 : r.passed ?? 0,
    list: old || r.list === "basing" ? "universe" : r.list, checks: r.checks ?? [],
    reason: old ? "The new rules check this stock in the next evening scan." : r.reason ?? "", buy: r.buy ?? null, average: r.average ?? null, beat: r.beat ?? null,
    phase: r.phase ?? null, phaseEarly: r.phase_confidence === "early",
  };
}

// A stock with no row in the scan: outside the index, or a local run without an evening scan.
export const unscanned = (symbol: string, ltp: number, changePct: number, reason: string): ScanRow =>
  ({ ...EMPTY, symbol, ltp, changePct, score: 0, list: "universe", reason });

export const withDetail = (row: ScanRow, d: AnalysisResult): ScanRow =>
  ({ ...row, phaseDetail: d.phase ?? null, reading: readingOf(d) });
