// Chart colours read from the theme tokens in styles.css (see DESIGN.md), so the chart follows light / dark.
// Canvas code can't use CSS variables directly: call chartColors() when the chart is (re)built.
const css = (name: string, fallback: string) =>
  (typeof document === "undefined" ? "" : getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || fallback;

export function chartColors() {
  return {
    bull: css("--bull", "#15803D"),
    bear: css("--bear", "#B91C1C"),
    warn: css("--warn", "#B45309"),
    accent: css("--accent-cta", "#2563EB"),
    fg: css("--fg", "#161A22"),
    text: css("--fg-2", "#4B5366"),
    muted: css("--fg-3", "#626A7E"),
    grid: css("--chart-grid", "rgba(20,27,40,0.06)"),
    border: css("--hairline", "rgba(20,27,40,0.10)"),
    font: "'JetBrains Mono', ui-monospace, monospace",
  };
}
