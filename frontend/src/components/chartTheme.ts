// Chart colours read from the theme tokens in styles.css (see DESIGN.md), so the chart follows light / dark.
// Canvas code can't use CSS variables directly: call chartColors() when the chart is (re)built.
const css = (name: string, fallback: string) =>
  (typeof document === "undefined" ? "" : getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || fallback;

export function chartColors() {
  return {
    bull: css("--bull-mark", "#059669"),
    bear: css("--bear-mark", "#DC2626"),
    warn: css("--warn-mark", "#D97706"),
    accent: css("--accent-cta", "#2563EB"),
    fg: css("--fg", "#0F172A"),
    text: css("--fg-2", "#475569"),
    muted: css("--fg-3", "#64748B"),
    average: css("--series-7", "#6a4ce2"),
    nifty: css("--series-3", "#00b894"),
    grid: css("--chart-grid", "#EEF2F6"),
    border: css("--hairline", "#E2E8F0"),
    canvas: css("--canvas", "#F8FAFC"),
    font: "'JetBrains Mono', ui-monospace, monospace",
  };
}
