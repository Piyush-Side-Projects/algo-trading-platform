// Scanner lists for the left rail, from the evening job's stored scan (backend app/picks/rules.py):
// Universe = the numbers pass, Radar = the company passes too, Opportunity = every check answered and the price is right: a buy for
// the next open. "own" = held, or on the older Multibagger list, but not passing the numbers.
import type { PickCheck, SpeedSign, StoredScanRow, ThemeTrend } from "../api";
import type { AnalysisResult, MarketPhase, PhaseResult } from "../types";
import { readingOf, type Reading } from "./plan";

export type List = "opportunity" | "radar" | "universe" | "own";
export interface ScanRow {
  symbol: string;
  name: string;
  theme: string;
  themeTrend: ThemeTrend | null; // null = no scan has read it yet, or too few companies
  ltp: number;
  changePct: number;
  list: List;
  reason: string;
  notice: string; // a bonus or split the board will decide on
  pick: NonNullable<StoredScanRow["pick"]> | null;
  ready: boolean; // the price is ready
  signs: SpeedSign[]; // that its price ran too fast
  open: number; // company checks not answered yet
  company: PickCheck[];
  price: PickCheck[]; // numbers and price
  wrongIf: string;
  score: number; total: number; // setup stage: checks passed so far, of all that decide (the numbers every listed stock passes left out)
  phase: MarketPhase | null; phaseEarly: boolean; // Daily, from the evening scan
  // the open stock's chart reading, from its own Daily analysis: context, never part of the call
  phaseDetail: PhaseResult | null;
  reading: Reading | null; // its averages, RSI, 1-year range and the levels around the price
}

const EMPTY = { name: "", theme: "", notice: "", pick: null, ready: false, signs: [], open: 0, company: [], price: [], wrongIf: "", themeTrend: null, score: 0, total: 0, phase: null, phaseEarly: false, phaseDetail: null, reading: null };
const GIVEN = ["value", "profit"]; // true of every stock on a list
const deciding = (r: StoredScanRow) => [...(r.company ?? []), ...(r.checks ?? []).filter((c) => !GIVEN.includes(c.key))];

export const fromStored = (r: StoredScanRow): ScanRow => ({
  ...EMPTY, symbol: r.symbol, name: r.name ?? "", theme: r.theme ?? "", ltp: r.close ?? 0, changePct: r.change_pct ?? 0, list: r.list, reason: r.reason ?? "",
  notice: r.notice ?? "", pick: r.pick ?? null, ready: !!r.ready, signs: r.signs ?? [], open: r.open ?? 0, company: r.company ?? [], price: r.checks ?? [], wrongIf: r.wrong_if ?? "",
  themeTrend: r.theme_trend ?? null, score: deciding(r).filter((c) => c.ok).length, total: deciding(r).length, phase: r.phase ?? null, phaseEarly: r.phase_confidence === "early",
});

// A stock with no row in the scan: not one the setup picks, or a local run without an evening scan.
export const unscanned = (symbol: string, ltp: number, changePct: number, reason: string): ScanRow =>
  ({ ...EMPTY, symbol, ltp, changePct, list: "own", reason });

export const withDetail = (row: ScanRow, d: AnalysisResult): ScanRow =>
  ({ ...row, phaseDetail: d.phase ?? null, reading: readingOf(d) });
