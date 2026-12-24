// NSE market status from the clock and the bundled holiday calendar: no API calls. Hours are IST whatever the
// browser's time zone. The calendar is src/nse-holidays.json (a copy of backend/app/data/nse_holidays.json).
import { useEffect, useState } from "react";
import cal from "../nse-holidays.json";

const YEARS = cal.years as Record<string, Record<string, string>>;
const IST_MS = 330 * 60_000;
const PRE_OPEN = 9 * 60, OPEN = 9 * 60 + 15, CLOSE = 15 * 60 + 30;

export type MarketPhase = "open" | "pre_open" | "closed";
export interface MarketStatus {
  phase: MarketPhase;
  label: string; // "Market open", "Pre-open", "Market closed"
  traded: boolean; // today's session has started: it is open, or it closed earlier today
  reason: string; // "Closes 15:30", "Christmas", "Weekend", "Opens 9:15"...
  next: string | null; // "Mon 21 Dec, 9:15" when closed
  calendarKnown: boolean; // false: no holiday list for this year yet, so holidays are not known
  changesAt: number; // ms epoch of the next phase change (for the re-render timer)
}

// An IST wall-clock view of an instant: a Date whose UTC fields read as IST.
const ist = (ms: number) => new Date(ms + IST_MS);
export const istDay = (ms: number) => key(ist(ms));
const key = (d: Date) => d.toISOString().slice(0, 10);
const holidayOn = (d: Date) => YEARS[String(d.getUTCFullYear())]?.[key(d)] ?? null;
const tradingDay = (d: Date) => d.getUTCDay() !== 0 && d.getUTCDay() !== 6 && !holidayOn(d);
// ms epoch of an IST wall-clock minute on the IST day `d`.
const at = (d: Date, minute: number) => Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()) + minute * 60_000 - IST_MS;
const dayLabel = (d: Date) => d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

function nextOpenDay(d: Date): Date {
  const n = new Date(d);
  for (let i = 0; i < 15; i++) {
    n.setUTCDate(n.getUTCDate() + 1);
    if (tradingDay(n)) return n;
  }
  return n;
}

export function marketStatus(nowMs: number): MarketStatus {
  const d = ist(nowMs);
  const minute = d.getUTCHours() * 60 + d.getUTCMinutes();
  const calendarKnown = String(d.getUTCFullYear()) in YEARS;
  const closed = (reason: string, nd: Date, traded = false): MarketStatus => ({
    phase: "closed", traded, label: "Market closed", reason, next: `${dayLabel(nd)}, 9:15`, calendarKnown,
    changesAt: key(nd) === key(d) ? at(d, PRE_OPEN) : at(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + 1)), 0),
  });
  if (!tradingDay(d)) return closed(holidayOn(d) ?? "Weekend", nextOpenDay(d));
  if (minute < PRE_OPEN) return closed("Opens 9:15", d);
  if (minute < OPEN) return { phase: "pre_open", traded: false, label: "Market pre-open", reason: "Opens 9:15", next: null, calendarKnown, changesAt: at(d, OPEN) };
  if (minute < CLOSE) return { phase: "open", traded: true, label: "Market open", reason: "Closes 15:30", next: null, calendarKnown, changesAt: at(d, CLOSE) };
  return closed("Closed for the day", nextOpenDay(d), true);
}

// Re-reads only at the next phase change (or when the tab comes back), never on an interval.
export function useMarketStatus(): MarketStatus {
  const [s, setS] = useState(() => marketStatus(Date.now()));
  useEffect(() => {
    const t = window.setTimeout(() => setS(marketStatus(Date.now())), Math.max(1000, s.changesAt - Date.now() + 500));
    const onShow = () => { if (document.visibilityState === "visible") setS(marketStatus(Date.now())); };
    document.addEventListener("visibilitychange", onShow);
    return () => { window.clearTimeout(t); document.removeEventListener("visibilitychange", onShow); };
  }, [s.changesAt]);
  return s;
}
