// Bell in the top bar: unread count, the alert list (newest first), and where alerts reach you (this device, Telegram).
// Alerts come from the backend (/api/alerts): evening digest, buy-zone calls, Kite login link, fills, stop / T1 / target.
import { useCallback, useEffect, useState } from "react";
import { Bell, BellRing } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";
import { disablePush, enablePush, pushState, type PushState } from "./push";

interface Alert { id: string; kind: string; title: string; body: string; symbol?: string | null; read: boolean; created: string; link?: string }
interface Telegram { linked: boolean; name?: string | null; error?: string }

const POLL_MS = 60_000;
const ICON = { size: 15, strokeWidth: 1.5 } as const;

// One signal colour per kind of alert, from the DESIGN.md tokens: green = act / in your favour, red = exit, amber = needs you.
const TONE: Record<string, string> = {
  opportunity: "bg-bull", manage_t1: "bg-bull", manage_final: "bg-bull",
  manage_stop: "bg-bear", kite_login: "bg-warn", data: "bg-warn", fill: "bg-cta", digest: "bg-fg-3",
  manage_book_partial: "bg-bull", manage_move_stop: "bg-warn", manage_exit: "bg-bear", adopted: "bg-cta", closed_outside: "bg-warn",
};

function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(`/api${path}`);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

export default function AlertBell() {
  const [items, setItems] = useState<Alert[]>([]);
  const [unread, setUnread] = useState(0);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);

  const load = useCallback(() => {
    get<{ unread: number; items: Alert[] }>("/alerts")
      .then((a) => { setItems(a.items); setUnread(a.unread); setFailed(false); })
      .catch(() => setFailed(true));
  }, []);
  useEffect(() => {
    load();
    const t = window.setInterval(load, POLL_MS);
    const vis = () => { if (document.visibilityState === "visible") load(); };
    document.addEventListener("visibilitychange", vis);
    return () => { window.clearInterval(t); document.removeEventListener("visibilitychange", vis); };
  }, [load]);

  const markAll = async () => {
    await fetch("/api/alerts/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    setItems((xs) => xs.map((x) => ({ ...x, read: true })));
    setUnread(0);
  };

  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (o) load(); }}>
      <PopoverTrigger asChild>
        <button type="button" aria-label={unread ? `Alerts, ${unread} unread` : "Alerts"}
          className={cn("relative grid size-7 place-items-center rounded-sm text-fg-2 transition-colors hover:bg-elevated hover:text-fg",
            open && "bg-elevated text-fg")}>
          {unread ? <BellRing {...ICON} /> : <Bell {...ICON} />}
          {unread > 0 && (
            <span className="num absolute -top-0.5 -right-0.5 grid h-3.5 min-w-3.5 place-items-center rounded-sm bg-cta px-0.5 text-[9px] leading-none font-semibold text-canvas">
              {unread > 99 ? "99+" : unread}
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="flex max-h-[min(560px,75vh)] w-[min(380px,calc(100vw-16px))] flex-col p-0">
        <div className="flex h-10 shrink-0 items-center justify-between border-b border-hairline px-3">
          <span className="text-[13px] font-semibold">Alerts</span>
          <button type="button" onClick={markAll} disabled={!unread}
            className="text-[12px] text-fg-2 transition-colors hover:text-fg disabled:text-fg-3">Mark all read</button>
        </div>

        <ol className="min-h-0 flex-1 overflow-y-auto" aria-label="Alerts, newest first">
          {failed && items.length === 0 && (
            <li className="px-3 py-6 text-[12px] text-fg-2">Alerts can't be loaded: the backend isn't connected yet.</li>
          )}
          {!failed && items.length === 0 && (
            <li className="px-3 py-6 text-[12px] text-fg-2">No alerts yet. The evening scan posts its first digest at 6:30 PM on weekdays.</li>
          )}
          {items.map((a) => <AlertRow key={a.id} a={a} />)}
        </ol>

        <DeliverySettings />
      </PopoverContent>
    </Popover>
  );
}

function AlertRow({ a }: { a: Alert }) {
  const body = (
    <>
      <span className={cn("my-0.5 w-[3px] shrink-0 self-stretch rounded-sm", TONE[a.kind] ?? "bg-fg-3")} aria-hidden />
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-3">
          <span className={cn("truncate text-[13px]", a.read ? "text-fg-2" : "font-semibold text-fg")}>{a.title}</span>
          <time dateTime={a.created} className="num shrink-0 text-[11px] text-fg-3">{ago(a.created)}</time>
        </span>
        <span className="mt-0.5 line-clamp-2 block text-[12px] leading-snug text-fg-2">{a.body}</span>
      </span>
    </>
  );
  const cls = "flex gap-2.5 border-b border-hairline px-3 py-2.5 last:border-b-0";
  return (
    <li>
      {a.link ? <a href={a.link} className={cn(cls, "transition-colors hover:bg-elevated")}>{body}</a> : <div className={cls}>{body}</div>}
    </li>
  );
}

// Where alerts reach you besides the bell. Each control names what happens when tapped.
function DeliverySettings() {
  const [push, setPush] = useState<PushState | null>(null);
  const [tg, setTg] = useState<Telegram | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    pushState().then(setPush).catch(() => setPush("unsupported"));
    get<Telegram>("/telegram/status").then(setTg).catch(() => setTg(null));
  }, []);

  const togglePush = async () => {
    setBusy(true); setError("");
    try { setPush(push === "on" ? await disablePush() : await enablePush()); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  return (
    <div className="shrink-0 space-y-2 border-t border-hairline bg-canvas px-3 py-2.5 text-[12px]">
      <div className="flex items-center justify-between gap-3">
        <span className="text-fg-2">This device</span>
        {push === "on" || push === "off" ? (
          <button type="button" onClick={togglePush} disabled={busy}
            className={cn("h-6 rounded-sm px-2 transition-colors disabled:opacity-60",
              push === "on" ? "border border-hairline text-fg-2 hover:text-fg" : "bg-cta text-canvas hover:bg-cta/90")}>
            {push === "on" ? "Turn off notifications" : "Allow notifications"}
          </button>
        ) : (
          <span className="text-right text-fg-3">
            {push === "denied" ? "Notifications blocked in browser settings"
              : push === "unsupported" ? "This browser can't show notifications" : push === null ? "…" : "See below"}
          </span>
        )}
      </div>
      {push === "needs-home-screen" && (
        <p className="leading-snug text-fg-2">
          On iPhone and iPad, notifications only work from the Home Screen app: tap Share, then Add to Home Screen, open the app from that icon and allow notifications here.
        </p>
      )}
      <div className="flex items-center justify-between gap-3">
        <span className="text-fg-2">Telegram</span>
        {tg?.linked ? (
          <span className="text-bull">Linked{tg.name ? ` to ${tg.name}` : ""}</span>
        ) : (
          <a href="/api/telegram/link" target="_blank" rel="noreferrer"
            onClick={() => window.setTimeout(() => get<Telegram>("/telegram/status").then(setTg).catch(() => undefined), 15_000)}
            className="h-6 rounded-sm border border-hairline px-2 leading-6 text-fg-2 transition-colors hover:text-fg">Connect Telegram</a>
        )}
      </div>
      {tg?.error && !tg.linked && (
        <p className="leading-snug text-fg-3">
          {/not set/.test(tg.error) ? "Telegram isn't set up yet: add the bot token from @BotFather (steps in docs/AWS.md)." : tg.error}
        </p>
      )}
      {error && <p className="leading-snug text-bear">{error}</p>}
    </div>
  );
}
