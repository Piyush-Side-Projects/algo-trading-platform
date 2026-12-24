// Small shared marks: the call action tag and the market phase.
import { cn } from "@/lib/utils";
import type { CallAction, MarketPhase } from "../types";

// Setup stage: one bar for each check that decides, filled as they pass.
export function Readiness({ score, total }: { score: number; total: number }) {
  const tone = score === total ? "bg-bull" : score >= total - 2 ? "bg-warn" : "bg-fg-2";
  return (
    <span className="inline-flex items-center gap-1.5" role="img" aria-label={`${score} of ${total} checks passed`} title={`${score} of ${total} checks passed`}>
      <span className="flex gap-[2px]" aria-hidden>
        {Array.from({ length: total }, (_, i) => <span key={i} className={cn("h-2.5 w-[3px] rounded-[1px]", i < score ? tone : "bg-fg-3/25")} />)}
      </span>
      <span className="text-fg-2">{score}</span>
    </span>
  );
}

const ACTION_TONE: Record<CallAction, string> = {
  exit: "border-bear/40 bg-bear-tint text-bear", book_partial: "border-warn/40 bg-warn-tint text-warn",
  move_stop: "border-cta/40 bg-cta-tint text-fg", hold: "border-hairline bg-elevated text-fg", no_plan: "border-hairline bg-elevated text-fg-2",
};
const ACTION_LABEL: Record<CallAction, string> = { exit: "Exit", book_partial: "Book partial", move_stop: "Stop moved", hold: "Hold", no_plan: "No plan" };

export function ActionTag({ a }: { a: CallAction }) {
  return <span className={cn("inline-flex h-5 items-center rounded-sm border px-1.5 text-[11px] font-medium", ACTION_TONE[a])}>{ACTION_LABEL[a]}</span>;
}

// Market phase mark: a small square in the phase colour and the phase name. Quieter than the call tag on purpose,
// so the two never read as the same thing.
const PHASE_TONE: Record<MarketPhase, string> = { accumulation: "bg-cta", markup: "bg-bull", distribution: "bg-warn", markdown: "bg-bear" };
export const PHASE_LABEL: Record<MarketPhase, string> = { accumulation: "Accumulation", markup: "Markup", distribution: "Distribution", markdown: "Markdown" };

export function PhaseDot({ phase, early }: { phase: MarketPhase; early?: boolean }) {
  const name = `${PHASE_LABEL[phase]}${early ? " (early)" : ""}`;
  return <span role="img" aria-label={`Phase ${name}`} title={name}
    className={cn("inline-block size-1.5 shrink-0 rounded-[1px]", PHASE_TONE[phase], early && "opacity-50")} />;
}

export function PhaseMark({ phase, early, className }: { phase: MarketPhase; early?: boolean; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", className)}>
      <span aria-hidden className={cn("inline-block size-1.5 shrink-0 rounded-[1px]", PHASE_TONE[phase], early && "opacity-50")} />
      <span className="text-fg">{PHASE_LABEL[phase]}</span>
      {early && <span className="text-fg-3">early</span>}
    </span>
  );
}
