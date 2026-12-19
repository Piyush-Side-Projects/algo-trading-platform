// Scanner lists for the left rail: Opportunity (price in the buy zone), Radar (in range, waiting), Universe (everything).
//
// Until the backend scanner lands, each symbol's list and readiness come from its /analysis result:
// - if the 7-stage model is in the result (video 31), its current setup's passed stages are the score;
// - otherwise a provisional 7-check read built from the existing engines (marked "provisional" in the UI).
import type { AnalysisResult, Direction, Quote } from "../types";

// Video 31 types, kept local so this file works before and after the 7-stage model is merged.
export interface StageResult { stage: string; title: string; status: "pass" | "fail" | "skipped"; detail: string }
export interface StageSetup {
  id: number; direction: Direction; stages: StageResult[]; passed: number; first_failed: string | null; blocker: string | null;
  entry: number | null; stop: number | null; t1: number | null; final: number | null; r_t1: number | null; r_final: number | null; note: string;
}
export interface StageModel { current: StageSetup | null; rules_version: string }
export const sevenStage = (d: AnalysisResult): StageModel | null => (d as AnalysisResult & { seven_stage?: StageModel }).seven_stage ?? null;

export type List = "opportunity" | "radar" | "universe";
export interface Check { key: string; title: string; status: "pass" | "fail" | "skipped"; detail: string }
export interface ScanRow {
  symbol: string;
  ltp: number;
  changePct: number;
  bias: Direction | "ranging";
  score: number; // stages passed, 0-7
  checks: Check[];
  list: List;
  source: "seven_stage" | "provisional";
  blocker: string | null;
  entry: number | null;
  stop: number | null;
  target: number | null;
}

const RECENT = 20; // candles that count as "recent" for a sweep or an internal break

export function provisionalChecks(d: AnalysisResult): { bias: Direction | "ranging"; checks: Check[] } {
  const last = d.candles.length - 1;
  const close = d.candles[last]?.close ?? 0;
  const bias = d.htf_trend && d.htf_trend !== "ranging" ? d.htf_trend : d.external.trend;
  const bull = bias === "bullish";
  const dir: Direction | null = bias === "ranging" ? null : bias;
  const pd = d.premium_discount.current;
  const inside = (lo: number, hi: number) => close >= Math.min(lo, hi) && close <= Math.max(lo, hi);

  const sweep = dir && [...d.liquidity.sweeps].reverse().find((s) => s.direction === dir && s.index >= last - RECENT && s.status !== "broke_through");
  const ob = dir && d.order_blocks.find((o) => o.direction === dir && o.valid && o.status !== "invalidated" && inside(o.low, o.high));
  const fvg = dir && d.fvgs.find((g) => g.direction === dir && g.status !== "invalidated" && g.status !== "mitigated" && inside(g.bottom, g.top));
  const zone = dir && d.zones.find((z) => z.direction === dir && z.status !== "invalidated" && inside(z.bottom, z.top));
  const ote = d.ote.current;
  const oteLive = dir && ote && ote.direction === dir && (ote.state === "waiting" || ote.state === "entry" || ote.state === "forming");
  const brk = dir && [...d.internal.events].reverse().find((e) => e.direction === dir && e.index >= last - RECENT);

  const c = (key: string, title: string, ok: boolean | null, pass: string, fail: string): Check =>
    ({ key, title, status: ok === null ? "skipped" : ok ? "pass" : "fail", detail: ok === null ? "Needs a bias first." : ok ? pass : fail });

  const checks: Check[] = [
    c("bias", "Higher-timeframe bias", bias !== "ranging", `${d.htf_interval ?? d.interval} trend ${bias}.`, "Higher timeframe is ranging: no side to trade."),
    c("structure", "Structure agrees", dir ? d.external.trend === dir : null, `${d.interval} external structure is ${d.external.trend} too.`, `${d.interval} structure is ${d.external.trend}, against the bias.`),
    c("location", bull ? "In discount" : "In premium", dir && pd ? (bull ? close <= pd.equilibrium : close >= pd.equilibrium) : dir ? false : null,
      pd ? `Close ${close.toFixed(2)} is ${bull ? "below" : "above"} the 50% line ${pd.equilibrium.toFixed(2)}.` : "",
      pd ? `Close ${close.toFixed(2)} is on the wrong side of 50% (${pd.equilibrium.toFixed(2)}).` : "No current impulse range."),
    c("liquidity", "Liquidity taken", dir ? Boolean(sweep) : null, sweep ? `${sweep.side === "sell_side" ? "Sell-side" : "Buy-side"} sweep at ${sweep.level.toFixed(2)}.` : "", `No sweep in the last ${RECENT} candles.`),
    c("zone", "At an OB / FVG / zone", dir ? Boolean(ob || fvg || zone) : null,
      ob ? `Inside order block ${ob.low.toFixed(2)}-${ob.high.toFixed(2)}.` : fvg ? `Inside FVG ${fvg.bottom.toFixed(2)}-${fvg.top.toFixed(2)}.` : zone ? `Inside ${zone.kind} zone ${zone.bottom.toFixed(2)}-${zone.top.toFixed(2)}.` : "",
      "Price is not inside a live order block, gap or zone."),
    c("ote", "OTE 62-79%", dir ? Boolean(oteLive) : null, ote ? `OTE ${ote.zone[0].toFixed(2)}-${ote.zone[1].toFixed(2)} is ${ote.state}.` : "", "No live OTE leg with the bias."),
    c("trigger", "Lower-timeframe trigger", dir ? Boolean(brk) : null, brk ? `Internal ${brk.kind} ${brk.direction} at ${brk.level.toFixed(2)}.` : "", `No internal break with the bias in the last ${RECENT} candles.`),
  ];
  return { bias, checks };
}

export function scan(q: Quote, d: AnalysisResult): ScanRow {
  const model = sevenStage(d);
  const { bias, checks: prov } = provisionalChecks(d);
  const pass = (k: string) => prov.find((c) => c.key === k)?.status === "pass";
  const ote = d.ote.current;

  let checks = prov, score = prov.filter((c) => c.status === "pass").length, source: ScanRow["source"] = "provisional";
  let blocker = prov.find((c) => c.status === "fail")?.detail ?? null;
  let entry = ote?.entry ?? null, stop = ote?.stop ?? null, target = ote?.final ?? ote?.t1 ?? null;
  if (model?.current) {
    const s = model.current;
    checks = s.stages.map((x) => ({ key: x.stage, title: x.title, status: x.status, detail: x.detail }));
    score = s.passed; source = "seven_stage"; blocker = s.blocker;
    entry = s.entry; stop = s.stop; target = s.final ?? s.t1;
  }

  const inBuyZone = pass("bias") && pass("location") && (pass("zone") || pass("ote"));
  const inRange = pass("bias") && d.premium_discount.current !== null;
  const list: List = inBuyZone ? "opportunity" : inRange ? "radar" : "universe";
  return { symbol: q.symbol, ltp: q.ltp, changePct: q.change_pct, bias, score, checks, list, source, blocker, entry, stop, target };
}
