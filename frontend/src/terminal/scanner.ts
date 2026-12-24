// Scanner lists for the left rail, from the evening job's stored scan (backend app/picks/rules.py):
// Universe = the numbers pass, Radar = the company passes too, Opportunity = every check answered and the price is right: a buy for
// the next open. "own" = held, or on the older Multibagger list, but not passing the numbers.
import type { PickCheck, StoredScanRow } from "../api";
import type { AnalysisResult, BookRead, PhaseResult, ZoneRead } from "../types";

export type List = "opportunity" | "radar" | "universe" | "own";
export interface ScanRow {
  symbol: string;
  name: string;
  theme: string;
  ltp: number;
  changePct: number;
  list: List;
  reason: string;
  notice: string; // a bonus or split the board will decide on
  pick: NonNullable<StoredScanRow["pick"]> | null;
  ready: boolean; // the price is ready
  open: number; // company checks not answered yet
  company: PickCheck[];
  price: PickCheck[]; // numbers and price
  wrongIf: string;
  // the open stock's chart reading, from its own Daily analysis: context, never part of the call
  phaseDetail: PhaseResult | null;
  zoneDetail: ZoneRead | null;
  bookDetail: BookRead | null;
}

const EMPTY = { name: "", theme: "", notice: "", pick: null, ready: false, open: 0, company: [], price: [], wrongIf: "", phaseDetail: null, zoneDetail: null, bookDetail: null };

export const fromStored = (r: StoredScanRow): ScanRow => ({
  ...EMPTY, symbol: r.symbol, name: r.name ?? "", theme: r.theme ?? "", ltp: r.close ?? 0, changePct: r.change_pct ?? 0, list: r.list, reason: r.reason ?? "",
  notice: r.notice ?? "", pick: r.pick ?? null, ready: !!r.ready, open: r.open ?? 0, company: r.company ?? [], price: r.checks ?? [], wrongIf: r.wrong_if ?? "",
});

// A stock with no row in the scan: not one the setup picks, or a local run without an evening scan.
export const unscanned = (symbol: string, ltp: number, changePct: number, reason: string): ScanRow =>
  ({ ...EMPTY, symbol, ltp, changePct, list: "own", reason });

export const withDetail = (row: ScanRow, d: AnalysisResult): ScanRow =>
  ({ ...row, phaseDetail: d.phase ?? null, zoneDetail: d.zone_read ?? null, bookDetail: d.book ?? null });
