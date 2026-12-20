// Settings, opened from the gear in the top bar: appearance, where alerts reach you and which ones, risk limits,
// and the Kite connection. Everything is saved on the server, so the phone and the desktop share it.
import { useEffect, useRef, useState } from "react";
import { LogIn, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { disablePush, enablePush, pushState, type PushState } from "../notify/push";
import { useDesk } from "../terminal/desk";
import { loadSettings, saveSettings, useSettings, type AlertTypes } from "./store";

const ALERTS: { key: keyof AlertTypes; label: string; hint: string }[] = [
  { key: "entries", label: "Entry calls", hint: "A stock reaches its buy zone" },
  { key: "management", label: "Trade management", hint: "Change the stop-loss, book the partial, exit" },
  { key: "fills", label: "Fills", hint: "New trades on Kite and holdings taken over" },
  { key: "kite_login", label: "Kite login reminder", hint: "8:30 AM on trading days" },
  { key: "digest", label: "Evening summary", hint: "Scan results and data warnings" },
];

const RISK: { key: string; label: string; unit: string; step: number }[] = [
  { key: "risk_pct", label: "Risk per trade", unit: "% of equity", step: 0.1 },
  { key: "max_position_pct", label: "Largest position", unit: "% of equity", step: 1 },
  { key: "daily_limit_r", label: "Daily loss limit", unit: "R", step: 0.5 },
  { key: "weekly_limit_r", label: "Weekly loss limit", unit: "R", step: 0.5 },
  { key: "max_new_trades_day", label: "New trades a day", unit: "max", step: 1 },
  { key: "cooldown_minutes", label: "Break after a loss", unit: "minutes", step: 5 },
];

interface Telegram { linked: boolean; name?: string | null; error?: string }

export default function SettingsPanel() {
  const ref = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const on = () => setOpen(true);
    window.addEventListener("open-settings", on);
    loadSettings();
    return () => window.removeEventListener("open-settings", on);
  }, []);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} aria-labelledby="settings-title" onClose={() => setOpen(false)}
      onClick={(e) => { if (e.target === ref.current) setOpen(false); }}
      className="m-0 ml-auto h-full max-h-none w-[min(420px,100vw)] border-l border-hairline bg-panel p-0 text-fg backdrop:bg-canvas/60">
      {open && <Body onClose={() => setOpen(false)} />}
    </dialog>
  );
}

function Body({ onClose }: { onClose: () => void }) {
  const s = useSettings();
  const { offline } = useDesk();
  return (
    <div className="flex h-full flex-col">
      <header className="flex h-11 shrink-0 items-center justify-between border-b border-hairline px-4">
        <h2 id="settings-title" className="text-[14px] font-semibold">Settings</h2>
        <button type="button" onClick={onClose} aria-label="Close settings"
          className="grid size-7 place-items-center rounded-sm text-fg-2 transition-colors hover:bg-elevated hover:text-fg"><X size={15} strokeWidth={1.5} /></button>
      </header>
      <div className="min-h-0 flex-1 overflow-auto">
        {offline && <p className="border-b border-hairline bg-bear-tint px-4 py-2 text-[12px] text-bear">Backend not connected: changes stay on this device.</p>}
        <Section title="Appearance">
          <Line label="Theme">
            <Segmented value={s?.theme ?? (document.documentElement.dataset.theme === "dark" ? "dark" : "light")}
              options={[["light", "Light"], ["dark", "Dark"]]} onChange={(v) => saveSettings({ theme: v as "light" | "dark" })} />
          </Line>
          <Line label="Hide amounts" hint="Rupee values show as X's">
            <Switch on={s?.hide_amounts ?? localStorage.getItem("showRupeePnl") !== "1"} onChange={(v) => saveSettings({ hide_amounts: v })} label="Hide amounts" />
          </Line>
        </Section>
        <Notifications />
        <Section title="Alert types" note="Every alert stays in the bell; these choose what is also sent to your phone.">
          {ALERTS.map((a) => (
            <Line key={a.key} label={a.label} hint={a.hint}>
              <Switch on={s?.alerts[a.key] ?? true} disabled={!s} onChange={(v) => saveSettings({ alerts: { [a.key]: v } as unknown as AlertTypes })} label={a.label} />
            </Line>
          ))}
        </Section>
        <Risk />
        <Kite />
      </div>
    </div>
  );
}

function Notifications() {
  const s = useSettings();
  const [push, setPush] = useState<PushState | null>(null);
  const [tg, setTg] = useState<Telegram | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    pushState().then(setPush).catch(() => setPush("unsupported"));
    fetch("/api/telegram/status").then((r) => (r.ok ? r.json() : null)).then(setTg).catch(() => setTg(null));
  }, []);
  const togglePush = async () => {
    setBusy(true); setError("");
    try { setPush(push === "on" ? await disablePush() : await enablePush()); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return (
    <Section title="Notifications">
      <Line label="Push notifications" hint="To every phone, iPad or browser that allowed them">
        <Switch on={s?.push_enabled ?? true} disabled={!s} onChange={(v) => saveSettings({ push_enabled: v })} label="Push notifications" />
      </Line>
      <Line label="This device" hint={push === "needs-home-screen" ? "On iPhone and iPad: Share, Add to Home Screen, then allow here" : push === "denied" ? "Blocked in the browser's settings" : push === "unsupported" ? "This browser can't show notifications" : undefined}>
        {push === "on" || push === "off" ? (
          <button type="button" onClick={togglePush} disabled={busy}
            className={cn("h-7 rounded-sm px-2.5 text-[12px] transition-colors disabled:opacity-60",
              push === "on" ? "border border-hairline text-fg-2 hover:text-fg" : "bg-cta text-[var(--on-accent)] hover:bg-cta/90")}>
            {push === "on" ? "Turn off here" : "Allow notifications"}
          </button>
        ) : <span className="text-[12px] text-fg-3">{push === null ? "…" : "Not available"}</span>}
      </Line>
      <Line label="Telegram" hint={tg?.linked ? `Linked${tg.name ? ` to ${tg.name}` : ""}` : tg?.error && /not set/.test(tg.error) ? "Bot token not set up yet" : "Not linked"}>
        {tg?.linked ? (
          <Switch on={s?.telegram_enabled ?? true} disabled={!s} onChange={(v) => saveSettings({ telegram_enabled: v })} label="Telegram" />
        ) : (
          <a href="/api/telegram/link" target="_blank" rel="noreferrer"
            className="flex h-7 items-center rounded-sm border border-hairline px-2.5 text-[12px] text-fg-2 transition-colors hover:text-fg">Connect</a>
        )}
      </Line>
      {error && <p className="px-4 pb-2 text-[12px] text-bear">{error}</p>}
    </Section>
  );
}

function Risk() {
  const { gate, refreshAccount } = useDesk();
  const [draft, setDraft] = useState<Record<string, number>>({});
  const [state, setState] = useState<"idle" | "saving" | "saved" | string>("idle");
  useEffect(() => { if (gate) setDraft(gate.params); }, [gate]);
  if (!gate) return null;
  const dirty = RISK.some((r) => draft[r.key] !== gate.params[r.key]);
  const save = async () => {
    setState("saving");
    try { await api.setRisk({ ...gate.params, ...draft }); refreshAccount(); setState("saved"); }
    catch (e) { setState(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <Section title="Risk">
      {RISK.map((r) => (
        <Line key={r.key} label={r.label} hint={r.unit}>
          <input type="number" step={r.step} value={draft[r.key] ?? ""} aria-label={r.label}
            onChange={(e) => { setDraft((d) => ({ ...d, [r.key]: Number(e.target.value) })); setState("idle"); }}
            className="num h-7 w-20 rounded-sm border border-hairline bg-canvas px-2 text-right text-[12px] text-fg outline-none focus-visible:border-cta" />
        </Line>
      ))}
      <div className="flex items-center justify-end gap-3 px-4 pb-3">
        {state !== "idle" && state !== "saving" && <span className={cn("text-[12px]", state === "saved" ? "text-bull" : "text-bear")}>{state === "saved" ? "Saved" : state}</span>}
        <button type="button" onClick={save} disabled={!dirty || state === "saving"}
          className="h-7 rounded-sm bg-cta px-3 text-[12px] text-[var(--on-accent)] transition-colors hover:bg-cta/90 disabled:opacity-40">Save risk limits</button>
      </div>
    </Section>
  );
}

function Kite() {
  const { kite, offline } = useDesk();
  const connected = !!kite?.status.connected;
  return (
    <Section title="Kite">
      <Line label={connected ? "Connected" : "Not connected"} hint={connected ? kite?.status.message : "Log in once each trading day"}>
        {!connected && !offline && kite?.status.login_url && (
          <a href={kite.status.login_url} className="flex h-7 items-center gap-1.5 rounded-sm border border-hairline px-2.5 text-[12px] text-fg hover:bg-elevated">
            <LogIn size={14} strokeWidth={1.5} />Log in
          </a>
        )}
      </Line>
    </Section>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section className="border-b border-hairline py-1">
      <h3 className="px-4 pt-3 pb-1 text-[12px] font-medium text-fg-2">{title}</h3>
      {note && <p className="px-4 pb-1 text-[11px] leading-snug text-fg-3">{note}</p>}
      {children}
    </section>
  );
}

function Line({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-4 px-4 py-1.5">
      <div className="min-w-0">
        <div className="text-[13px] text-fg">{label}</div>
        {hint && <div className="text-[11px] leading-snug text-fg-3">{hint}</div>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function Switch({ on, onChange, label, disabled }: { on: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}
      className={cn("relative h-5 w-9 rounded-full transition-colors disabled:opacity-40", on ? "bg-cta" : "bg-fg-3/40")}>
      <span className={cn("absolute top-0.5 left-0.5 size-4 rounded-full bg-panel shadow-sm transition-transform", on && "translate-x-4")} />
    </button>
  );
}

function Segmented({ value, options, onChange }: { value: string; options: [string, string][]; onChange: (v: string) => void }) {
  return (
    <div role="radiogroup" className="flex h-7 rounded-sm border border-hairline">
      {options.map(([v, l], i) => (
        <button key={v} type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)}
          className={cn("px-2.5 text-[12px] text-fg-2 transition-colors hover:text-fg", i > 0 && "border-l border-hairline", value === v && "bg-cta-tint text-fg")}>{l}</button>
      ))}
    </div>
  );
}
