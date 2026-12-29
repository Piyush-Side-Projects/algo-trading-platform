// The call for the open stock in one tag and one line: the same words in the call panel and on the chart.
import type { Buys, BuyOrder, BuyState } from "../types";
import type { ScanRow } from "./scanner";

export type Action = "buy" | "wait" | "none";
export interface Call { action: Action; tag: string; say: string; order: BuyOrder | null; block: string } // block: what stops it, in the few words the verdict bar has room for
export const TAG_TONE: Record<Action, string> = {
  buy: "border-bull/40 bg-bull-tint text-bull", wait: "border-warn/40 bg-warn-tint text-warn", none: "border-hairline bg-elevated text-fg-2",
};

export const price = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const dayOf = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

const REFUSED: Record<Exclude<BuyState, "buy">, { tag: string; block: string }> = {
  login: { tag: "Buy at the open", block: "log in to Kite for the share count" }, held: { tag: "Held", block: "already holding it" }, full: { tag: "No place", block: "all 10 places taken" },
  theme: { tag: "Theme full", block: "3 stocks of this theme already" }, spare: { tag: "Spare", block: "new trades of the day used up" }, paused: { tag: "Paused", block: "new buys are paused" },
  blocked: { tag: "Don't buy", block: "account rule" }, skip: { tag: "Don't buy", block: "price moved too far" }, no_money: { tag: "Don't buy", block: "not enough money" }, over: { tag: "Too late", block: "the buy day is over" },
};
const COMPANY: Record<string, string> = { growth: "last quarter too weak", cash: "profit without cash", one_off: "one-time profit", auditor: "auditor objects", pledge: "promoter shares pledged", news: "filing to read first" };
const PRICE: Record<string, string> = { strong: "price not strong enough", high: "too far under its high" };

/** The prices of a stock on the Opportunity list: a buy's, and just the same when only the account stops it (one share costs too much, no place
    left, buys paused). Held stocks have their trade instead. A price that ran away shows the most the buy allowed, never the price now. */
export function levelsOf(o: BuyOrder | null): BuyOrder | null {
  if (!o || o.state === "held") return null;
  return o.state === "skip" ? { ...o, price: o.highest, stop: (o.stop * o.highest) / o.price } : o;
}

// null while the buys of the scan are still loading.
export function readCall(row: ScanRow, buys: Buys | null): Call | null {
  if (row.list === "opportunity") {
    if (!buys) return null;
    const o = buys.orders.find((x) => x.symbol === row.symbol) ?? null;
    if (o && (o.state === "buy" || o.state === "login")) {
      const sell = o.target ? ` and a sell order at ${price(o.target)}` : "";
      if (o.until) return { action: "buy", tag: `Buy at ${price(o.highest)}`, order: o, block: o.state === "login" ? REFUSED.login.block : "",
        say: `Set a buy order at ${price(o.highest)} on Kite, valid until ${dayOf(o.until)}. If it isn't reached by then, buy at the open after that.` };
      return { action: "buy", tag: "Buy at the open", order: o, block: o.state === "login" ? REFUSED.login.block : "",
        say: `Buy at the market open on ${dayOf(o.session)}, then set the stop-loss${sell} on Kite. Skip it if it opens above ${price(o.highest)}.` };
    }
    if (o) { const r = REFUSED[o.state as Exclude<BuyState, "buy">]; return { action: o.state === "spare" || o.state === "full" ? "wait" : "none", tag: r.tag, order: o, say: o.why, block: r.block }; }
  }
  const failed = row.company.find((c) => c.ok === false), open = `${row.open} open ${row.open === 1 ? "check" : "checks"}`;
  const waits = row.price.find((c) => !c.ok);
  const block = failed ? COMPANY[failed.key] ?? "a company check failed" : row.ready && row.open ? open : waits ? PRICE[waits.key] ?? "price not ready" : row.open ? open : "not a buy of the setup";
  if (row.list === "radar") return { action: "wait", tag: row.ready && row.open ? open : "Wait", order: null, say: row.reason, block };
  return { action: "none", tag: row.pick ? "Not now" : "No trade", order: null, say: row.reason, block };
}
