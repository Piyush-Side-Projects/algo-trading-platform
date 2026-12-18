export const money = (n: number) => (Math.abs(n) < 0.005 ? 0 : n).toLocaleString("en-IN", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
export const pct = (n: number) => `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
export const day = (ts: string) => new Date(ts).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
export const tone = (n: number) => (n > 0 ? "up" : n < 0 ? "down" : "");
