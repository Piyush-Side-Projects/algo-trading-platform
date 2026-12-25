// The indicators the buy and sell rules read, worked out from the candles on the chart (today's live one included).
// The rules themselves run on evening closes in the backend (app/picks, app/calls/breakout.py, app/growth/hold.py): keep the numbers equal.
import type { Candle } from "../types";

export const HIGH_BARS = 250; // a buy is within 10% of the high of the last year
export const VOLUME_BARS = 20; // "usual volume": the average of the 20 days before
export const LEAD_VOLUME = 1.5; // times the usual volume: drawn in full colour

export const STRENGTH_BARS = 63; // sessions: 3 months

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

const day = (ts: string) => new Date(Date.parse(ts) + 330 * 60_000).toISOString().slice(0, 10); // in India

// For each candle, how much more (+) or less (-) the stock made than the Nifty 50 over the 3 months up to it, in percentage points.
// Read from Daily closes on every timeframe, and only from days up to the candle, so a date says the same wherever the chart stands.
// null = under 3 months of prices before it, or no evening close yet.
export function strength(c: Candle[], daily: Candle[], nifty: Candle[]): (number | null)[] {
  const days = daily.map((k) => day(k.ts)), index = nifty.map((k) => day(k.ts)), first = days[0], last = days[days.length - 1];
  const upTo = (list: string[], d: string) => { let lo = 0, hi = list.length; while (lo < hi) { const m = (lo + hi) >> 1; if (list[m] <= d) lo = m + 1; else hi = m; } return lo - 1; };
  return c.map((k, i) => {
    const next = i + 1 < c.length ? day(c[i + 1].ts) : null, own = day(k.ts);
    if (!last || own > last) return null;
    // the last day inside the candle: its own on 1D and 4H, the week's last on 1W
    const edge = next === null ? days.length - 1 : upTo(days, next), at = next !== null && next !== own && days[edge] === next ? edge - 1 : edge;
    const now = at < 0 ? -1 : upTo(index, days[at]), then = now - STRENGTH_BARS;
    if (then < 0 || index[then] < first || days[at] > index[index.length - 1]) return null;
    const before = daily[upTo(days, index[then])].close;
    return (daily[at].close / before - nifty[now].close / nifty[then].close) * 100;
  });
}

// 1,24,000 -> 1.24L, as volumes are read in India.
export function shortVolume(v: number): string {
  const [n, unit] = v >= 1e7 ? [v / 1e7, "Cr"] : v >= 1e5 ? [v / 1e5, "L"] : v >= 1e3 ? [v / 1e3, "K"] : [v, ""];
  return `${n.toFixed(unit && n < 100 ? (n < 10 ? 2 : 1) : 0)}${unit}`;
}
