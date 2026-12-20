// Small shared marks: 7-stage readiness bars and the call action tag.
import { cn } from "@/lib/utils";
import type { CallAction } from "../types";

export function Readiness({ score }: { score: number }) {
  return (
    <span className="inline-flex items-center gap-1" aria-label={`${score} of 7 stages`}>
      <span className="flex gap-[2px]" aria-hidden>
        {Array.from({ length: 7 }, (_, i) => (
          <span key={i} className={cn("h-2.5 w-[3px] rounded-[1px]", i < score ? (score >= 6 ? "bg-bull" : score >= 4 ? "bg-warn" : "bg-fg-2") : "bg-fg-3/25")} />
        ))}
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
