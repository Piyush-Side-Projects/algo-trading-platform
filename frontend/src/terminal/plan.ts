// The numbers the call panel and the chart share, worked out from the open stock's Daily candles: the buy price, stop-loss, guide
// target and reward for each rupee at risk of every stock, whatever its verdict, and where it stands in its 1-year range.
// Reading only: a real order and its price come from the backend (app/picks); any other stock gets the price the same rule would ask.
import type { ScanRow } from "./scanner";
import type { AnalysisResult, BuyOrder, Candle, PositionCall } from "../types";

const YEAR_BARS = 250, AVERAGE_BARS = 50, RSI_BARS = 14;
export const STOP = 0.2; // STOP in backend app/picks/exits.py: keep equal
// The buy rule, equal to backend app/picks/rules.py (NEAR_HIGH, STRONG, SIX_MONTHS) and timing.py (CUT, TICKS).
const NEAR_HIGH = 0.9, STRONG = 0.2, SIX_MONTHS = 124, CUT = 0.75;
const TICKS: [number, number][] = [[250, 0.01], [1_000, 0.05], [5_000, 0.1], [10_000, 0.5], [20_000, 1], [Infinity, 5]]; // NSE's price steps
const OVERBOUGHT = 70, OVERSOLD = 30;
// Fibonacci extension of the 1-year range, the target when no earlier high is left above: near for a breakout trade, farther for a stock held for months.
export const TRADE_EXTENSION = 1.272, LONG_EXTENSION = 1.618;

export interface YearRange { low: number; high: number; from: string } // from: the day the first of the two was made
export interface Reading {
  range: YearRange;
  average: number | null; // of the last 50 closes
  rsiDay: number | null; rsiWeek: number | null;
  close: number; // of the last stored evening
  six: number | null; // price change in 6 months
  move: number | null; // an average day's move, as a part of the price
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
  const average = closes.length >= AVERAGE_BARS ? closes.slice(-AVERAGE_BARS).reduce((a, b) => a + b, 0) / AVERAGE_BARS : null;
  const day = rsi(closes), ago = closes[closes.length - 1 - SIX_MONTHS];
  const moves = c.slice(-RSI_BARS).map((k, i, a) => { const p = c[c.length - a.length + i - 1]?.close ?? k.open; return Math.max(k.high, p) - Math.min(k.low, p); });
  const move = moves.length === RSI_BARS ? moves.reduce((a, b) => a + b, 0) / RSI_BARS / close : null;
  return {
    close, move, six: ago ? close / ago - 1 : null,
    range: { low: lo.low, high: hi.high, from: lo.ts < hi.ts ? lo.ts : hi.ts },
    average, rsiDay: day, rsiWeek: rsi(weekCloses(c)),
    highs: [...new Set([...(d.key_levels ?? []).map((l) => l.price), hi.high])].filter((p) => p > close).sort((a, b) => a - b),
  };
}

export interface Reads { heat: string | null; value: string | null } // RSI; P/E against the growth of the profit
/** Usual limits, untested: no call reads them. */
export function readsOf(row: ScanRow): Reads {
  const r = row.reading, pay = row.pick && row.pick.year > 0 ? row.pick.pe / (row.pick.year * 100) : null; // PEG
  return {
    heat: !r || r.rsiDay === null ? null : Math.max(r.rsiDay, r.rsiWeek ?? 0) >= OVERBOUGHT ? "Overbought" : r.rsiDay <= OVERSOLD ? "Oversold" : "Not overbought",
    value: pay === null ? null : pay > 2 ? "Overvalued" : pay < 1 ? "Cheap for its growth" : "Fair for its growth",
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

/** The day price of backend app/picks/timing.py: the last close less three quarters of an average day's move, at a price NSE takes. */
export function dayPrice(close: number, move: number): number {
  const raw = close * (1 - CUT * move), tick = TICKS.find(([top]) => raw <= top)![1];
  return Number((Math.floor(raw / tick + 1e-6) * tick).toFixed(2));
}

// How the buy price reads: a limit for the day; near the close, when that wasn't reached; at the open, not over `limit` (a bonus or split
// notice); or not before the price is back over it.
export type Way = "limit" | "close" | "open" | "above";
export interface Plan {
  way: Way;
  limit: number; // the buy price as shown: the most to pay, the price to ask, or the price to be back over
  buy: number; // the price the rest is worked out at
  stop: number;
  target: Target | null;
  planned: number | null; // reward to risk at `buy`
  reading?: boolean; // the chart is still being read, so the target isn't known yet
}

/** The prices of a stock on Opportunity or Radar: its order's when the scan made one, also when only the account stops it, else those the same rule would ask
    now. Null while its chart is still being read. A stock held on Kite has no order, but reads like the rest. */
export function planFor(row: ScanRow, order: BuyOrder | null): Plan | null {
  const r = row.reading, done = (way: Way, limit: number, buy: number, stop: number, sell: number | null = null): Plan => {
    const target = sell ? { price: sell, from: "sell order" } : r && targetOf(r, buy, stop, LONG_EXTENSION);
    return { way, limit, buy, stop, target, planned: target && rewardOf(target.price, buy, stop), reading: !r && !sell };
  };
  if (order && order.state !== "held") {
    // The price ran past the most to pay: the levels are those of that limit, never of the price now.
    const buy = order.state === "skip" ? order.highest : order.price;
    return done(order.closing ? "close" : order.ask ? "limit" : "open", order.highest, buy, (order.stop * buy) / order.price, order.target);
  }
  if (!r) return null;
  const at = (way: Way, price: number, limit = price) => done(way, limit, price, price * (1 - STOP));
  const six = row.pick ? row.pick.six : r.six, need = Math.max(NEAR_HIGH * r.range.high, six !== null && six <= STRONG ? (r.close / (1 + six)) * (1 + STRONG) : 0);
  if (!row.ready && need > r.close) return at("above", need);
  return at("limit", r.move !== null ? dayPrice(r.close, r.move) : r.close);
}

/** What a Radar stock still needs before it is a buy, exactly: open checks, a filing to read, and the price it has to be back over. */
export function waitsFor(row: ScanRow, plan: Plan | null, ltp: number): string[] {
  const px = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const out = row.list === "own" ? ["Numbers that pass the Universe: profit up over 25% in a year and 10% in 6 months, worth ₹5,000 to 60,000 crore, ₹5 crore traded a day"] : [];
  out.push(...row.company.filter((c) => !c.ok).map((c) => (c.ok === null ? `An answer to an open check: ${c.text}` : c.text)));
  const late = row.price.filter((c) => !c.ok);
  if (plan?.way === "above" && !row.ready)
    out.push(`A close over ₹${px(plan.limit)}: ${ltp >= plan.limit ? "the price is over it now, tonight's scan decides" : `${((plan.limit / ltp - 1) * 100).toFixed(1)}% above the price now`}${late.length ? `. ${late.map((c) => c.text).join(". ")}` : ""}`);
  else out.push(...late.map((c) => c.text));
  return out.length ? out : ["Tonight's scan, which sets its buy price"];
}

/** Where the price stands against the buy price. */
export const zoneOf = (p: Plan, ltp: number) => (p.way === "close" ? "In the buy zone" : p.way === "above" ? (ltp >= p.limit ? "In the buy zone" : "Under the buy zone") : ltp <= p.limit ? "In the buy zone" : "Above the buy zone");

/** A held stock: the target of its own plan, else the same guide, read from the price it was bought at. */
export function heldTarget(r: Reading | null, p: PositionCall): Target | null {
  if (p.target !== null) return { price: p.target, from: "its plan" };
  const stop = p.initial_stop ?? p.stop;
  return r && stop !== null && stop < p.avg_price ? targetOf({ ...r, highs: r.highs.filter((h) => h > p.ltp) }, p.avg_price, stop, p.rule === "multibagger" || p.rule === "strong" ? LONG_EXTENSION : TRADE_EXTENSION) : null;
}
