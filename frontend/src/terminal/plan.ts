// The numbers the call panel and the chart share, worked out from the open stock's Daily candles: the buy price, stop-loss, guide
// target and reward for each rupee at risk of every stock, whatever its verdict, and where it stands in its 1-year range.
// Reading only: a real order and its price come from the backend (app/picks); any other stock gets the price the same rule would ask.
import type { SpeedSign } from "../api";
import type { ScanRow } from "./scanner";
import type { AnalysisResult, BuyOrder, Candle, PositionCall } from "../types";

const YEAR_BARS = 250, AVERAGE_BARS = 50, RSI_BARS = 14;
export const STOP = 0.2; // STOP in backend app/picks/exits.py: keep equal
// The buy rule, equal to backend app/picks/rules.py (NEAR_HIGH, STRONG, SIX_MONTHS), timing.py (the six signs) and orders.py (OVERPAY).
const NEAR_HIGH = 0.9, STRONG = 0.2, SIX_MONTHS = 124, STRETCHED = 3, OVERPAY = 0.05;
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
  signs: SpeedSign[]; // that the price ran too fast, for a stock the scan has none of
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

/** The six signs of backend app/picks/timing.py. */
function signsOf(c: Candle[], average: number, day: number | null, move: number): SpeedSign[] {
  const last = c[c.length - 1], over = last.close / average - 1, since = (n: number) => last.close / c[c.length - 1 - n].close - 1;
  const usual = c.slice(-21, -1).reduce((a, k) => a + k.volume, 0) / 20, times = usual ? last.volume / usual : 0;
  const top = last.close > Math.max(...c.slice(0, -1).map((k) => k.high)), pc = (x: number) => `${(Math.abs(x) * 100).toFixed(1)}%`;
  const way = (x: number, days: number) => `${x >= 0 ? "Up" : "Down"} ${pc(x)} in ${days} days`;
  return [
    { key: "over", on: over > 0.15, text: `${pc(over)} ${over >= 0 ? "over" : "under"} its 50-day average`, limit: "over 15%" },
    { key: "rsi", on: (day ?? 0) >= OVERBOUGHT, text: `RSI ${day?.toFixed(1) ?? "not known"}`, limit: `${OVERBOUGHT} or more` },
    { key: "five", on: since(5) > 0.1, text: way(since(5), 5), limit: "over 10%" },
    { key: "twenty", on: since(20) > 0.2, text: way(since(20), 20), limit: "over 20%" },
    { key: "move", on: move > 0.045, text: `Moves ${pc(move)} on an average day`, limit: "over 4.5%" },
    { key: "volume", on: top && times >= 2, text: `${top ? "New 1-year high" : "No new 1-year high"}, ${times.toFixed(1)}x its usual volume`, limit: "a new high on 2x" },
  ];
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
    close, move, six: ago ? close / ago - 1 : null, signs: average !== null && move !== null && c.length > AVERAGE_BARS ? signsOf(c, average, day, move) : [],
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

// How the buy price reads: at the open, not over `limit`; a lower price asked for on Kite; or not before the price is back over it.
export type Way = "open" | "limit" | "above";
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
    return done(order.until ? "limit" : "open", order.highest, buy, (order.stop * buy) / order.price, order.target);
  }
  if (!r) return null;
  const at = (way: Way, price: number, limit = price) => done(way, limit, price, price * (1 - STOP));
  const six = row.pick ? row.pick.six : r.six, need = Math.max(NEAR_HIGH * r.range.high, six !== null && six <= STRONG ? (r.close / (1 + six)) * (1 + STRONG) : 0);
  if (!row.ready && need > r.close) return at("above", need);
  const on = (row.signs.length ? row.signs : r.signs).filter((x) => x.on).length;
  return on >= STRETCHED && r.move !== null ? at("limit", r.close * (1 - r.move)) : at("open", r.close, r.close * (1 + OVERPAY));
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
export const zoneOf = (p: Plan, ltp: number) => (p.way === "above" ? (ltp >= p.limit ? "In the buy zone" : "Under the buy zone") : ltp <= p.limit ? "In the buy zone" : "Above the buy zone");

/** A held stock: the target of its own plan, else the same guide, read from the price it was bought at. */
export function heldTarget(r: Reading | null, p: PositionCall): Target | null {
  if (p.target !== null) return { price: p.target, from: "its plan" };
  const stop = p.initial_stop ?? p.stop;
  return r && stop !== null && stop < p.avg_price ? targetOf({ ...r, highs: r.highs.filter((h) => h > p.ltp) }, p.avg_price, stop, p.rule === "multibagger" || p.rule === "strong" ? LONG_EXTENSION : TRADE_EXTENSION) : null;
}
