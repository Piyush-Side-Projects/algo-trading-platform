// The indicators the buy and sell rules read, worked out from the candles on the chart (today's live one included).
// The rules themselves run on evening closes in the backend (app/picks, app/calls/breakout.py, app/growth/hold.py): keep the numbers equal.
import type { Candle } from "../types";

export const HIGH_BARS = 250; // a buy is within 10% of the high of the last year
export const VOLUME_BARS = 20; // "usual volume": the average of the 20 days before
export const LEAD_VOLUME = 1.5; // times the usual volume: drawn in full colour

export interface Point { ts: string; value: number }

// Average close of the last n candles, the candle itself included.
export function average(c: Candle[], n: number): Point[] {
  let sum = 0;
  return c.flatMap((k, i) => {
    sum += k.close - (i >= n ? c[i - n].close : 0);
    return i >= n - 1 ? [{ ts: k.ts, value: sum / n }] : [];
  });
}

// For each candle, the high of the n before it.
export const highBefore = (c: Candle[], n = HIGH_BARS): Point[] =>
  c.slice(n).map((k, i) => ({ ts: k.ts, value: Math.max(...c.slice(i, i + n).map((x) => x.high)) }));

// For each candle, the average volume of the n before it; null while there are too few.
export function usualVolume(c: Candle[], n = VOLUME_BARS): (number | null)[] {
  let sum = 0;
  return c.map((k, i) => {
    const usual = i >= n ? sum / n : null;
    sum += k.volume - (i >= n ? c[i - n].volume : 0);
    return usual;
  });
}

// The Nifty 50 beside every candle: its last Daily close before the next candle starts, so it fits 1W, 1D and 4H alike.
export function niftyBeside(c: Candle[], nifty: Candle[]): (number | null)[] {
  let at = -1;
  const days = nifty.map((k) => Date.parse(k.ts)), last = days[days.length - 1] ?? 0;
  return c.map((k, i) => {
    const start = Date.parse(k.ts), end = i + 1 < c.length ? Date.parse(c[i + 1].ts) : Infinity;
    while (at + 1 < days.length && days[at + 1] < end) at++;
    return at < 0 || start - last > 86_400_000 ? null : nifty[at].close; // nothing for a candle newer than the stored index
  });
}

// Drawn from the stock's own price at candle `from`, the first one on screen: the stock above the line has beaten the index since then.
export function niftyFrom(c: Candle[], beside: (number | null)[], from: number): Point[] {
  const first = beside.findIndex((v, i) => i >= from && v !== null);
  if (first < 0) return [];
  const scale = c[first].close / beside[first]!;
  return c.flatMap((k, i) => (beside[i] === null ? [] : [{ ts: k.ts, value: beside[i]! * scale }]));
}

// 1,24,000 -> 1.24L, as volumes are read in India.
export function shortVolume(v: number): string {
  const [n, unit] = v >= 1e7 ? [v / 1e7, "Cr"] : v >= 1e5 ? [v / 1e5, "L"] : v >= 1e3 ? [v / 1e3, "K"] : [v, ""];
  return `${n.toFixed(unit && n < 100 ? (n < 10 ? 2 : 1) : 0)}${unit}`;
}
