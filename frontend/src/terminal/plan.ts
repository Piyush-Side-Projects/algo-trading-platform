// The numbers the call panel and the chart share, worked out from the open stock's Daily candles: the buy zone, when the price is
// right and when it ran too far, premium or discount in the 1-year range, a guide target, and the reward for each rupee at risk.
// Reading only: the call and its price come from the backend (app/picks).
import type { ScanRow } from "./scanner";
import type { AnalysisResult, Candle, PositionCall } from "../types";

const YEAR_BARS = 250, AVERAGE_BARS = 50, RSI_BARS = 14;
const ZONE = 0.05; // a guide for the older Multibagger list; the live setup has its own buy price (backend app/picks/timing.py)
export const STOP = 0.2; // STOP in backend app/picks/exits.py: keep equal
// My limits, the usual ones, untested as buy rules: RSI from 70, and this far over the 50-day average.
const OVERBOUGHT = 70, OVERSOLD = 30, TOO_HIGH = 0.15;
// Fibonacci extension of the 1-year range, the target when no earlier high is left above: near for a breakout trade, farther for a stock held for months.
export const TRADE_EXTENSION = 1.272, LONG_EXTENSION = 1.618;

export interface YearRange { low: number; high: number; from: string } // from: the day the first of the two was made
export interface Reading {
  range: YearRange;
  average: number | null; // of the last 50 closes
  rsiDay: number | null; rsiWeek: number | null;
  highs: number[]; // earlier highs above the last close that no candle has reached since, lowest first
}

/** Wilder's RSI of the last close. */
function rsi(closes: number[]): number | null {
  if (closes.length <= RSI_BARS * 2) return null; // too few to settle
  let up = 0, down = 0;
  closes.slice(1).forEach((c, i) => {
    const d = c - closes[i], n = Math.min(i + 1, RSI_BARS);
    up += (Math.max(d, 0) - up) / n; down += (Math.max(-d, 0) - down) / n;
  });
  return up + down === 0 ? 50 : (100 * up) / (up + down);
}

const DAY = 86_400_000;
/** The last close of each week; weeks start on Monday, in India time. */
function weekCloses(c: Candle[]): number[] {
  const by = new Map<number, number>();
  for (const k of c) by.set(Math.floor((Math.floor((Date.parse(k.ts) + 5.5 * 3_600_000) / DAY) + 3) / 7), k.close);
  return [...by.values()];
}

export function readingOf(d: AnalysisResult): Reading | null {
  const c = d.candles.slice(-YEAR_BARS);
  if (c.length < 2) return null;
  let lo = c[0], hi = c[0];
  for (const k of c) { if (k.low < lo.low) lo = k; if (k.high > hi.high) hi = k; }
  const closes = c.map((k) => k.close), close = closes[closes.length - 1];
  return {
    range: { low: lo.low, high: hi.high, from: lo.ts < hi.ts ? lo.ts : hi.ts },
    average: closes.length >= AVERAGE_BARS ? closes.slice(-AVERAGE_BARS).reduce((a, b) => a + b, 0) / AVERAGE_BARS : null,
    rsiDay: rsi(closes), rsiWeek: rsi(weekCloses(c)),
    highs: [...new Set([...(d.key_levels ?? []).map((l) => l.price), hi.high])].filter((p) => p > close).sort((a, b) => a - b),
  };
}

export type Tone = "good" | "warn" | "bad" | "plain";
export interface Read { say: string; tone: Tone }
export interface Timing {
  verdict: Read;
  price: Read;
  heat: Read | null; // RSI
  value: Read | null; // P/E against the growth of the profit
}

/** Where the price stands for a buy. A stock that made a new high every week is always "expensive"; only the first two move the verdict. */
export function timingOf(row: ScanRow, ltp: number): Timing | null {
  const r = row.reading;
  if (!r || r.average === null || !(ltp > 0)) return null;
  const over = ltp / r.average - 1, ph = row.phaseDetail, pc = (x: number) => `${(Math.abs(x) * 100).toFixed(0)}%`;
  const price: Read = over < 0 ? { say: "Under the buy zone", tone: "bad" } : over <= ZONE ? { say: "In the buy zone", tone: "good" }
    : over > TOO_HIGH ? { say: "Too high", tone: "bad" } : { say: "Above the buy zone", tone: "warn" };
  const hot = Math.max(r.rsiDay ?? 0, r.rsiWeek ?? 0) >= OVERBOUGHT;
  const heat: Read | null = r.rsiDay === null ? null : hot ? { say: "Overbought", tone: "warn" } : r.rsiDay <= OVERSOLD ? { say: "Oversold", tone: "plain" } : { say: "Not overbought", tone: "good" };
  const pay = row.pick && row.pick.year > 0 ? row.pick.pe / (row.pick.year * 100) : null; // PEG
  const value: Read | null = pay === null ? null : pay > 2 ? { say: "Overvalued", tone: "warn" } : pay < 1 ? { say: "Cheap for its growth", tone: "good" } : { say: "Fair for its growth", tone: "plain" };
  const falling = ph?.current?.phase === "markdown" ? "Daily" : ph?.higher?.phase === "markdown" ? "Weekly" : "";
  const verdict: Read = over < 0 ? { say: `Don't buy: ${pc(over)} under its 50-day average`, tone: "bad" }
    : falling ? { say: `Don't buy: the ${falling} phase is falling`, tone: "bad" }
    : over > TOO_HIGH ? { say: `Don't buy: ${pc(over)} over its 50-day average`, tone: "bad" }
    : over > ZONE ? { say: "Wait for a dip into the buy zone", tone: "warn" }
    : hot ? { say: "Wait: overbought", tone: "warn" } : { say: "Good time to buy", tone: "good" };
  return { verdict, price, heat, value };
}

/** 0 = the 1-year low, 100 = the 1-year high. */
export const placeIn = (r: YearRange, price: number) => Math.min(100, Math.max(0, r.high > r.low ? ((price - r.low) / (r.high - r.low)) * 100 : 50));
export const fibAt = (r: YearRange, pct: number) => r.low + ((r.high - r.low) * pct) / 100;

export interface Target { price: number; from: string } // from: where it comes from, in a few words
/** A guide, not a sell order: the first earlier high that pays at least the risk, else a Fibonacci extension. */
export function targetOf(r: Reading, buy: number, stop: number, extension: number): Target | null {
  const least = buy + (buy - stop), high = r.highs.find((p) => p >= least);
  if (high !== undefined) return { price: high, from: "earlier high" };
  const far = r.range.low + (r.range.high - r.range.low) * extension;
  return far > buy ? { price: far, from: `Fibonacci ${extension}` } : null;
}

export const rewardOf = (target: number, price: number, stop: number) => (price > stop ? Math.max(0, (target - price) / (price - stop)) : null);

export interface Plan {
  zone: [number, number] | null; // the 50-day average, and 5% over it
  reading?: boolean; // the chart is still being read, so the target isn't known yet
  buy: number; // the price the plan is worked out at: a call's, else the price now or the nearest edge of the zone
  stop: number;
  target: Target | null;
  planned: number | null; // reward to risk at `buy`
  now: { stop: number; reward: number | null } | null; // bought at the price now, when that is over the zone
}

/** For a stock without a call of the live setup. */
export function planOf(r: Reading | null, ltp: number): Plan | null {
  if (!r) return null;
  const zone: Plan["zone"] = r.average === null ? null : [r.average, r.average * (1 + ZONE)];
  const buy = zone ? Math.min(zone[1], Math.max(zone[0], ltp > 0 ? ltp : zone[1])) : null;
  if (buy === null) return null;
  const stop = buy * (1 - STOP);
  const target = targetOf(r, buy, stop, LONG_EXTENSION);
  const other = ltp > buy * 1.001, // under the zone it only looks cheap: the timing says don't
     nowStop = ltp * (1 - STOP);
  return { zone, buy, stop, target, planned: target && rewardOf(target.price, buy, stop), now: other ? { stop: nowStop, reward: target && rewardOf(target.price, ltp, nowStop) } : null };
}

/** A buy of the live setup: its own price and stop, never a second price beside them. */
export function planOfOrder(r: Reading | null, o: { price: number; stop: number; target: number | null }): Plan {
  const target = o.target ? { price: o.target, from: "sell order" } : r && targetOf(r, o.price, o.stop, LONG_EXTENSION);
  return { zone: null, buy: o.price, stop: o.stop, target, planned: target && rewardOf(target.price, o.price, o.stop), now: null, reading: !r && !o.target };
}

/** A held stock: the target of its own plan, else the same guide, read from the price it was bought at. */
export function heldTarget(r: Reading | null, p: PositionCall): Target | null {
  if (p.target !== null) return { price: p.target, from: "its plan" };
  const stop = p.initial_stop ?? p.stop;
  return r && stop !== null && stop < p.avg_price ? targetOf({ ...r, highs: r.highs.filter((h) => h > p.ltp) }, p.avg_price, stop, p.rule === "multibagger" || p.rule === "strong" ? LONG_EXTENSION : TRADE_EXTENSION) : null;
}
