// The numbers the call panel and the chart share, worked out from the open stock's Daily candles: where the price stands in its
// 1-year range (premium or discount), a guide target, and the reward for each rupee at risk. Reading only: no rule uses them.
import type { AnalysisResult, PositionCall } from "../types";

const YEAR_BARS = 250; // sessions, as in backend app/backtest/avoid.py
const ATR_BARS = 14, STOP_ATR = 2; // the live stop-loss (backend app/backtest/strong.py): keep equal
// Fibonacci extension of the 1-year range, the target when no earlier high is left above: near for a trade, farther for the long run.
export const TRADE_EXTENSION = 1.272, LONG_EXTENSION = 1.618;
export const MULTIBAGGER_STOP = 0.25; // backend app/growth/hold.py

export interface YearRange { low: number; high: number; from: string } // from: the day the first of the two was made
export interface Reading {
  range: YearRange;
  risk: number | null; // 2 average day-ranges in rupees: how far under the buy the live rules put the stop-loss
  highs: number[]; // earlier highs above the last close that no candle has reached since, lowest first
  support: number | null; // the nearest untouched low under it
}

export function readingOf(d: AnalysisResult): Reading | null {
  const c = d.candles.slice(-YEAR_BARS);
  if (c.length < 2) return null;
  let lo = c[0], hi = c[0];
  for (const k of c) { if (k.low < lo.low) lo = k; if (k.high > hi.high) hi = k; }
  const moves = c.slice(1).map((k, i) => Math.max(k.high, c[i].close) - Math.min(k.low, c[i].close)).slice(-ATR_BARS);
  const close = c[c.length - 1].close, levels = (d.key_levels ?? []).map((l) => l.price);
  const under = levels.filter((p) => p < close);
  return {
    range: { low: lo.low, high: hi.high, from: lo.ts < hi.ts ? lo.ts : hi.ts },
    risk: moves.length === ATR_BARS ? (STOP_ATR * moves.reduce((a, b) => a + b, 0)) / ATR_BARS : null,
    highs: [...new Set([...levels, hi.high])].filter((p) => p > close).sort((a, b) => a - b),
    support: under.length ? Math.max(...under) : null,
  };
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
  buy: number; // the price the plan is worked out at
  range: string; // the buy range in words
  stop: number;
  target: Target | null;
  planned: number | null; // reward to risk at `buy`
  now: number | null; // and at the price now, with the stop-loss such a buy would get
  nowStop: number | null;
}

/** `fixed`: the stop-loss of a call that is already out; without it the plan is what the next buy would look like. */
export function planOf(r: Reading | null, buy: number | null, range: string, ltp: number, stopFor: (price: number) => number | null, extension: number, fixed?: number): Plan | null {
  const stop = buy === null ? null : fixed ?? stopFor(buy);
  if (!r || buy === null || stop === null || stop <= 0 || stop >= buy) return null;
  const target = targetOf(r, buy, stop, extension), nowStop = ltp > 0 ? fixed ?? stopFor(ltp) : null;
  return { buy, range, stop, target, planned: target && rewardOf(target.price, buy, stop), nowStop, now: target && nowStop !== null ? rewardOf(target.price, ltp, nowStop) : null };
}

/** A held stock: the target of its own plan, else the same guide, read from the price it was bought at. */
export function heldTarget(r: Reading | null, p: PositionCall): Target | null {
  if (p.target !== null) return { price: p.target, from: "its plan" };
  const stop = p.initial_stop ?? p.stop;
  return r && stop !== null && stop < p.avg_price ? targetOf({ ...r, highs: r.highs.filter((h) => h > p.ltp) }, p.avg_price, stop, p.rule === "multibagger" ? LONG_EXTENSION : TRADE_EXTENSION) : null;
}
