// Scanner lists for the left rail, from the 7-stage model in each symbol's /analysis result:
// Opportunity = trap and confirmation passed (price is at, or heading into, the entry zone),
// Radar = bias is clear and the model is waiting for levels / the trap / confirmation,
// Universe = everything watched. Readiness = stages passed (each stage is a hard filter, so it counts in order).
import type { StoredScanRow } from "../api";
import type { AnalysisResult, Quote, StageResult, StageSetup, Trend } from "../types";

export type List = "opportunity" | "radar" | "universe";
export interface ScanRow {
  symbol: string;
  ltp: number;
  changePct: number;
  bias: Trend; // the setup's direction once stage 1 passes, otherwise the higher-timeframe trend
  score: number; // stages passed, 0-7
  stages: StageResult[];
  setup: StageSetup | null;
  rulesVersion: string;
  list: List;
  blocker: string | null;
}

const OPPORTUNITY_FROM = 5; // bias, levels, time, trap and confirmation passed
const CLOSED = new Set(["stopped", "t1_then_be", "final"]); // OTE outcomes; "open" and "t1_open" are still live

export function scan(q: Quote, d: AnalysisResult): ScanRow {
  const m = d.seven_stage;
  const s = m.current;
  const score = s?.passed ?? 0;
  const open = !s?.outcome || !CLOSED.has(s.outcome);
  const long = s?.direction === "bullish"; // cash delivery can't short: bearish setups stay in Universe
  const list: List = s && long && open && score >= OPPORTUNITY_FROM ? "opportunity" : s && long && score >= 1 ? "radar" : "universe";
  const bias: Trend = s && score >= 1 ? s.direction : d.htf_trend ?? d.external.trend;
  return {
    symbol: q.symbol, ltp: q.ltp, changePct: q.change_pct, bias, score, stages: s?.stages ?? [], setup: s, rulesVersion: m.rules_version,
    list, blocker: s ? s.blocker : "No liquidity sweep to evaluate yet.",
  };
}

// A row of the evening job's stored scan (backend app/scan/scanner.py decides the list). Stage detail comes from the
// selected stock's own analysis (withDetail).
export function fromStored(r: StoredScanRow): ScanRow {
  const trend = (r.htf_trend === "bullish" || r.htf_trend === "bearish" ? r.htf_trend : "ranging") as Trend;
  return {
    symbol: r.symbol, ltp: r.close ?? 0, changePct: r.change_pct ?? 0, bias: trend, score: r.passed ?? 0, stages: [], setup: null,
    rulesVersion: "", list: r.list, blocker: r.reason || null,
  };
}

export function withDetail(row: ScanRow, d: AnalysisResult): ScanRow {
  const local = scan({ symbol: row.symbol, ltp: row.ltp, change_pct: row.changePct } as Quote, d);
  return { ...local, ltp: row.ltp, changePct: row.changePct, list: row.list, blocker: row.blocker ?? local.blocker };
}
