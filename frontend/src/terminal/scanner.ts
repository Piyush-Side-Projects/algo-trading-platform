// Scanner lists for the left rail, from the 7-stage model in each symbol's /analysis result:
// Opportunity = trap and confirmation passed (price is at, or heading into, the entry zone),
// Radar = bias is clear and the model is waiting for levels / the trap / confirmation,
// Basing = no setup yet, accumulating near the range low (no readiness score),
// Universe = everything watched. Readiness = stages passed (each stage is a hard filter, so it counts in order).
import type { StoredScanRow } from "../api";
import type { AnalysisResult, BookRead, MarketPhase, PhaseResult, Quote, StageResult, StageSetup, Trend, ZoneRead } from "../types";

export type List = "opportunity" | "radar" | "basing" | "universe";
export interface ScanRow {
  symbol: string;
  ltp: number;
  changePct: number;
  bias: Trend; // the setup's direction once stage 1 passes, otherwise the higher-timeframe trend
  score: number; // stages passed, 0-7
  stages: StageResult[];
  setup: StageSetup | null;
  setupFrom: string | null; // Daily candle where the setup's leg ended (its levels are drawn from there)
  sweptAt: string | null; // Daily candle that swept the level
  rulesVersion: string;
  list: List;
  blocker: string | null;
  phase: MarketPhase | null; // Daily market phase
  phaseEarly: boolean;
  phaseWeekly: MarketPhase | null;
  phaseDetail: PhaseResult | null; // full read, from the stock's own Daily analysis
  zoneDetail: ZoneRead | null; // the candles at the call's demand zone
  bookDetail: BookRead | null; // volume profile read of the call
}

const OPPORTUNITY_FROM = 5; // bias, levels, time, trap and confirmation passed
const CLOSED = new Set(["stopped", "t1_then_be", "final"]); // OTE outcomes; "open" and "t1_open" are still live

export function scan(q: Quote, d: AnalysisResult): ScanRow {
  const m = d.seven_stage;
  const s = m.current;
  const score = s?.passed ?? 0;
  const open = !s?.outcome || !CLOSED.has(s.outcome);
  const long = s?.direction === "bullish"; // cash delivery can't short: bearish setups stay in Universe
  let list: List = s && long && open && score >= OPPORTUNITY_FROM ? "opportunity" : s && long && score >= 1 ? "radar" : "universe";
  let blocker = s ? s.blocker : "No liquidity sweep to evaluate yet.";
  // Market phase (backend scanner.classify does the same): a phase that blocks buys drops the stock to Universe;
  // a Universe stock accumulating near the range low goes on Basing.
  // A broken demand zone (closed through, not taken back) holds the buy: Opportunity drops to Radar.
  const zr = d.zone_read ?? null;
  if (zr?.hold_buy && list === "opportunity") { list = "radar"; blocker = `${zr.hold_buy}.`; }
  const ph = d.phase ?? null;
  if (ph?.buy_block && list !== "universe") { list = "universe"; blocker = ph.buy_block; }
  else if (ph?.basing && !ph.buy_block && list === "universe") list = "basing";
  const leg = s && d.ote.setups.find((x) => x.id === s.ote_id);
  const bias: Trend = s && score >= 1 ? s.direction : d.htf_trend ?? d.external.trend;
  return {
    symbol: q.symbol, ltp: q.ltp, changePct: q.change_pct, bias, score: list === "basing" ? 0 : score, stages: s?.stages ?? [], setup: s,
    setupFrom: s ? d.candles[leg ? leg.end_index : s.sweep_index]?.ts ?? null : null, sweptAt: s ? d.candles[s.sweep_index]?.ts ?? null : null, rulesVersion: m.rules_version,
    list, blocker, phase: ph?.current?.phase ?? null, phaseEarly: ph?.current?.confidence === "early", phaseWeekly: ph?.higher?.phase ?? null,
    phaseDetail: ph, zoneDetail: zr, bookDetail: d.book ?? null,
  };
}

// A row of the evening job's stored scan (backend app/scan/scanner.py decides the list). Stage detail comes from the
// selected stock's own analysis (withDetail).
export function fromStored(r: StoredScanRow): ScanRow {
  const trend = (r.htf_trend === "bullish" || r.htf_trend === "bearish" ? r.htf_trend : "ranging") as Trend;
  return {
    symbol: r.symbol, ltp: r.close ?? 0, changePct: r.change_pct ?? 0, bias: trend, score: r.passed ?? 0, stages: [], setup: null, setupFrom: null, sweptAt: null,
    rulesVersion: "", list: r.list, blocker: r.reason || null,
    phase: r.phase ?? null, phaseEarly: r.phase_confidence === "early", phaseWeekly: r.phase_higher ?? null, phaseDetail: null, zoneDetail: null, bookDetail: null,
  };
}

export function withDetail(row: ScanRow, d: AnalysisResult): ScanRow {
  const local = scan({ symbol: row.symbol, ltp: row.ltp, change_pct: row.changePct } as Quote, d);
  return { ...local, ltp: row.ltp, changePct: row.changePct, list: row.list, score: row.list === "basing" ? 0 : local.score, blocker: row.blocker ?? local.blocker };
}
