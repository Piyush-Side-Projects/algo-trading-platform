// Sutra mark: one thread that runs in from the left edge, turns into an S and ends in a knot (the call).
// Colours come from the theme tokens, so the tile is ink on the light theme and near-white on the dark one.
import { useId } from "react";
import { cn } from "@/lib/utils";

export const THREAD = "M21.5 9.6c-1.4-1.3-3.3-2-5.4-2-3.1 0-5.3 1.6-5.3 4 0 5.3 10.8 3.3 10.8 8.9 0 2.6-2.4 4.4-5.6 4.4c-3.2 0-5.2-1.4-8-1.4S3 24.9 0 24.9";

export function SutraMark({ size = 22, className }: { size?: number; className?: string }) {
  const clip = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className={cn("shrink-0", className)}>
      <clipPath id={clip}><rect width="32" height="32" rx="7" /></clipPath>
      <rect width="32" height="32" rx="7" className="fill-fg" />
      <path d={THREAD} clipPath={`url(#${clip})`} fill="none" strokeWidth="2.4" strokeLinecap="round" className="stroke-panel" />
      <circle cx="21.5" cy="9.6" r="2" className="fill-cta" />
    </svg>
  );
}

export function SutraLogo() {
  return (
    <span className="flex shrink-0 items-center gap-2" aria-label="Sutra">
      <SutraMark />
      <span className="text-[15px] font-semibold tracking-[-0.01em] text-fg" aria-hidden>Sutra</span>
    </span>
  );
}

// The start-up loader's animation (index.html), for panels while their data loads: the thread draws itself from the
// tail to the knot, then the knot lands. Static under reduced motion (styles.css).
export function SutraLoader({ size = 28, label = "Loading", className }: { size?: number; label?: string; className?: string }) {
  const clip = useId();
  return (
    <span role="status" aria-label={label} className={cn("inline-flex", className)}>
      <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className="sutra-loader shrink-0">
        <clipPath id={clip}><rect width="32" height="32" rx="7" /></clipPath>
        <rect width="32" height="32" rx="7" className="fill-fg" />
        <path d={THREAD} clipPath={`url(#${clip})`} pathLength={64} fill="none" strokeWidth="2.4" strokeLinecap="round" className="sutra-thread stroke-panel" />
        <circle cx="21.5" cy="9.6" r="2" className="sutra-knot fill-cta" />
      </svg>
    </span>
  );
}
