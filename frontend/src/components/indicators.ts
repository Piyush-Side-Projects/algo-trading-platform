// The indicators the buy and sell rules read, worked out from the candles on the chart (today's live one included).
// The rules themselves run on evening closes in the backend (app/backtest/strong.py, app/growth/hold.py): keep the numbers equal.
import type { Candle } from "../types";

export const HIGH_BARS = 20; // a breakout closes above the high of the 20 days before it
export const VOLUME_BARS = 20; // "usual volume": the average of the 20 days before
export const LEAD_VOLUME = 1.5; // times the usual volume a breakout needs
export const STRENGTH_BARS = 63; // strength is read over 3 months

export interface Point { ts: string; value: number }

// Average close of the last n candles, the candle itself included.
export function average(c: Candle[], n: number): Point[] {
  let sum = 0;
  return c.flatMap((k, i) => {
    sum += k.close - (i >= n ? c[i - n].close : 0);
    return i >= n - 1 ? [{ ts: k.ts, value: sum / n }] : [];
  });
}

// For each candle, the high of the n before it: the price its close had to beat.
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

const day = (ts: string) => new Date(Date.parse(ts) + 330 * 60_000).toISOString().slice(0, 10);

// The Nifty 50 over the last 3 months, drawn from the stock's own price at the start: the stock above the line has beaten it.
export function niftyFrom(c: Candle[], nifty: Candle[]): Point[] {
  const at = new Map(nifty.map((k) => [day(k.ts), k.close]));
  const part = c.slice(-STRENGTH_BARS - 1), first = part.findIndex((k) => at.has(day(k.ts)));
  if (first < 0) return [];
  const scale = part[first].close / at.get(day(part[first].ts))!;
  return part.slice(first).flatMap((k) => { const v = at.get(day(k.ts)); return v === undefined ? [] : [{ ts: k.ts, value: v * scale }]; });
}

// 1,24,000 -> 1.24L, as volumes are read in India.
export function shortVolume(v: number): string {
  const [n, unit] = v >= 1e7 ? [v / 1e7, "Cr"] : v >= 1e5 ? [v / 1e5, "L"] : v >= 1e3 ? [v / 1e3, "K"] : [v, ""];
  return `${n.toFixed(unit && n < 100 ? (n < 10 ? 2 : 1) : 0)}${unit}`;
}
