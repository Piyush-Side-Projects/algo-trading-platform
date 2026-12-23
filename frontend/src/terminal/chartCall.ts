// What the Call overlay draws: the same Daily call the right panel shows, as price levels, on every chart timeframe.
// Held stock: its open trade. Live setup: the order. Setup still forming: its planned levels, dashed. No setup: only
// what the panel says to watch (the range low to dip below, the demand zone).
import type { ChartCall, ChartCallLine } from "../components/StructureChart";
import type { PositionCall, StageSetup } from "../types";
import type { ScanRow } from "./scanner";

const CLOSED = new Set(["stopped", "final", "t1_then_be"]);
const DEAD = new Set(["missed", "shallow", "invalidated"]); // the pullback never came, or the swing low broke
const LIVE = new Set(["waiting", "forming", "entry"]);
const ZONE_STATE = { waiting: "waiting", approaching: "approaching", testing: "testing", defended: "defended", broken: "broken" } as const;

const px = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const inR = (p: number, ref: number | null, stop: number | null) => (ref != null && stop != null && ref > stop ? `, ${((p - ref) / (ref - stop)).toFixed(1)}R` : "");

// Every step passed (trade on), or ready for a limit buy.
const isLive = (s: StageSetup) => (s.first_failed === null || s.plan_ready) && s.ote_state != null && LIVE.has(s.ote_state);

function fromPosition(p: PositionCall): ChartCall | null {
  const lines: ChartCallLine[] = [{ price: p.avg_price, tone: "buy", label: `${p.adopted ? "Taken over" : "Bought"} ${px(p.avg_price)}` }];
  const risk0 = p.initial_stop ?? p.stop;
  if (p.stop != null) lines.push({ price: p.stop, tone: "stop", label: `Stop ${px(p.stop)}` });
  if (p.t1 != null && !p.t1_hit && p.t1 !== p.target) lines.push({ price: p.t1, tone: "target", label: `T1 ${px(p.t1)}${inR(p.t1, p.avg_price, risk0)}` });
  if (p.target != null) lines.push({ price: p.target, tone: "target", main: true, label: `Target ${px(p.target)}${inR(p.target, p.avg_price, risk0)}` });
  return { kind: "position", lines };
}

function fromSetup(s: StageSetup, row: ScanRow): ChartCall | null {
  if (s.direction !== "bullish" || s.stop == null || (s.outcome && CLOSED.has(s.outcome)) || (s.ote_state && DEAD.has(s.ote_state))) return null;
  const live = isLive(s);
  const ref = s.entry ?? s.limit_entry;
  if (ref == null || ref <= s.stop) return null;
  const lines: ChartCallLine[] = [
    { price: ref, tone: "buy", label: `${!live ? "Planned buy" : s.entry != null ? "Entry" : "Buy"} ${px(ref)}` },
    { price: s.stop, tone: "stop", label: `Stop ${px(s.stop)}` },
  ];
  if (s.t1 != null && s.final != null && s.final !== s.t1) lines.push({ price: s.t1, tone: "target", label: `T1 ${px(s.t1)}${inR(s.t1, ref, s.stop)}` });
  for (const st of s.steps ?? []) lines.push({ price: st.price, tone: "quiet", label: `${st.tag} ${px(st.price)}` });
  const goal = s.final ?? s.t1;
  if (goal != null) lines.push({ price: goal, tone: "target", main: true, label: `Target ${px(goal)}${inR(goal, ref, s.stop)}`, sub: s.final_tag ?? undefined });
  const swept = s.levels.find((l) => l.name === "swept level")?.price;
  return {
    kind: live ? "live" : "planned", from: row.setupFrom ?? undefined, lines, zone: s.zone ?? undefined,
    swept: swept != null && row.sweptAt ? { price: swept, ts: row.sweptAt, tag: s.swept_tag ?? null } : undefined,
  };
}

function watching(row: ScanRow): ChartCall | null {
  const lines: ChartCallLine[] = [];
  const ph = row.phaseDetail, z = row.zoneDetail;
  if (ph?.basing && ph.current) lines.push({ price: ph.current.range_low, tone: "watch", label: `Range low ${px(ph.current.range_low)}`, sub: "wait for a dip below" });
  if (z) lines.push({ price: z.top, tone: z.state === "broken" ? "quiet" : "buy", label: z.label, sub: ZONE_STATE[z.state] });
  return lines.length ? { kind: "watch", lines, zone: z && z.state !== "broken" ? [z.bottom, z.top] : undefined } : null;
}

export function chartCall(row: ScanRow | undefined, pos: PositionCall | undefined): ChartCall | null {
  if (pos) return fromPosition(pos);
  if (!row) return null;
  return (row.setup && fromSetup(row.setup, row)) || watching(row);
}
