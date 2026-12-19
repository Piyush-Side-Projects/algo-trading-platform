// Scanner lists for the left rail, from the 7-stage model (video 31) in each symbol's /analysis result:
// Opportunity = trap and confirmation passed (price is at, or heading into, the entry zone),
// Radar = bias is clear and the model is waiting for levels / the trap / confirmation,
// Universe = everything watched. Readiness = stages passed (each stage is a hard filter, so it counts in order).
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
  const list: List = s && open && score >= OPPORTUNITY_FROM ? "opportunity" : s && score >= 1 ? "radar" : "universe";
  const bias: Trend = s && score >= 1 ? s.direction : d.htf_trend ?? d.external.trend;
  return {
    symbol: q.symbol, ltp: q.ltp, changePct: q.change_pct, bias, score, stages: s?.stages ?? [], setup: s, rulesVersion: m.rules_version,
    list, blocker: s ? s.blocker : "No liquidity sweep to evaluate yet.",
  };
}
