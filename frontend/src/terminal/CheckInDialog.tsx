// The short check-in shown when Kite reports a new trade: one feeling and one line of notes, saved to the journal.
import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import type { CheckIn, Phase } from "../types";
import { useDesk } from "./desk";

const EMOTIONS = ["calm", "anxious", "frustrated", "excited"] as const;
const TITLE: Record<Phase, string> = { before: "New trade on Kite", during: "Partial exit on Kite", after: "Trade closed on Kite" };
const QUESTION: Record<Phase, string> = {
  before: "How did you feel going in?", during: "How do you feel with it running?", after: "How do you feel now it's closed?",
};
const px = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function CheckInDialog() {
  const { checkIns, answerCheckIn } = useDesk();
  const [later, setLater] = useState<Set<string>>(new Set());
  const c = checkIns.find((x) => !later.has(x.id));
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (c && !d.open) d.showModal();
    if (!c && d.open) d.close();
  }, [c]);
  return (
    <dialog ref={ref} aria-labelledby="checkin-title" onCancel={(e) => { e.preventDefault(); if (c) setLater((s) => new Set(s).add(c.id)); }}
      className="m-auto w-[min(420px,calc(100vw-32px))] rounded-md border border-hairline bg-panel p-0 text-fg backdrop:bg-canvas/70">
      {c && <Form key={c.id} c={c} onSave={(e, n) => answerCheckIn(c.id, e, n)} onLater={() => setLater((s) => new Set(s).add(c.id))} />}
    </dialog>
  );
}

function Form({ c, onSave, onLater }: { c: CheckIn; onSave: (emotion: string, note: string) => Promise<void>; onLater: () => void }) {
  const [emotion, setEmotion] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const against = c.message.includes("against the gate");
  return (
    <form method="dialog" className="flex flex-col gap-3 p-4" onSubmit={async (e) => {
      e.preventDefault();
      if (!emotion) return;
      setSaving(true); setError("");
      try { await onSave(emotion, note.trim()); } catch (err) { setError((err as Error).message); setSaving(false); }
    }}>
      <div>
        <h2 id="checkin-title" className="text-[14px] font-semibold">{TITLE[c.phase]}</h2>
        <p className="num mt-0.5 text-[12px] text-fg-2">
          <span className={c.side === "BUY" ? "text-bull" : "text-bear"}>{c.side === "BUY" ? "Bought" : "Sold"}</span> {c.quantity} {c.symbol} at {px(c.price)}
        </p>
        {c.message && <p className={cn("mt-2 rounded-sm px-2 py-1.5 text-[11px] leading-snug", against ? "bg-bear-tint text-bear" : "bg-elevated text-fg-2")}>{c.message}</p>}
      </div>
      <fieldset>
        <legend className="mb-1.5 text-[12px] text-fg">{QUESTION[c.phase]}</legend>
        <div role="radiogroup" className="grid grid-cols-4 gap-1">
          {EMOTIONS.map((e) => (
            <button key={e} type="button" role="radio" aria-checked={emotion === e} onClick={() => setEmotion(e)}
              className={cn("h-8 rounded-sm border text-[12px] capitalize transition-colors",
                emotion === e ? "border-cta bg-cta-tint text-fg" : "border-hairline text-fg-2 hover:bg-elevated hover:text-fg")}>
              {e}
            </button>
          ))}
        </div>
      </fieldset>
      <label className="flex flex-col gap-1 text-[12px] text-fg">
        One line of notes
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} placeholder="What you saw and why you acted"
          className="h-8 rounded-sm border border-hairline bg-canvas px-2 text-[12px] text-fg outline-none placeholder:text-fg-3 focus-visible:border-cta" />
      </label>
      {error && <p className="text-[12px] text-bear">{error}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onLater} className="h-8 rounded-sm px-3 text-[12px] text-fg-2 transition-colors hover:bg-elevated hover:text-fg">Later</button>
        <button type="submit" disabled={!emotion || saving}
          className="h-8 rounded-sm bg-cta-fill px-3 text-[12px] font-medium text-[var(--on-accent)] transition-opacity hover:opacity-90 disabled:bg-elevated disabled:text-fg-3">
          {saving ? "Saving…" : "Save to journal"}
        </button>
      </div>
    </form>
  );
}
