import { useEffect, useState } from "react";

export const money = (n: number) => (Math.abs(n) < 0.005 ? 0 : n).toLocaleString("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
export const pct = (n: number) => `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
export const day = (ts: string) => new Date(ts).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
export const tone = (n: number) => (n > 0 ? "up" : n < 0 ? "down" : "");

// A hidden amount keeps its width: every digit becomes X, separators stay ("12,450.00" -> "XX,XXX.XX").
export const mask = (text: string) => text.replace(/\d/g, "X");

// Think in R, not money. Live rupee P&L is hidden unless the user turns it on (kept in this browser).
const KEY = "showRupeePnl";
export function useShowMoney(): [boolean, (v: boolean) => void] {
  const [v, setV] = useState(() => localStorage.getItem(KEY) === "1");
  useEffect(() => {
    const on = () => setV(localStorage.getItem(KEY) === "1");
    window.addEventListener("rupee-pnl", on);
    return () => window.removeEventListener("rupee-pnl", on);
  }, []);
  return [v, (x: boolean) => {
    localStorage.setItem(KEY, x ? "1" : "0");
    window.dispatchEvent(new Event("rupee-pnl"));
    import("./settings/store").then((m) => m.saveSettings({ hide_amounts: !x }));
  }];
}
