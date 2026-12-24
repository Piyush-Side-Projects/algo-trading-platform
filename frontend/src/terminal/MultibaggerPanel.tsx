// Call panel for a stock on the Multibagger list: what to do now, its filings, his own checks until all are ticked, then
// the last price check, its results, and how it is sold. Texts and rules come from backend app/growth.
import { useState } from "react";
import { ChevronRight, ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { mask, useShowMoney } from "../format";
import type { Filing, GrowthCheck, GrowthRow, Multibagger, PositionCall } from "../types";
import { StatusIcon } from "./TradePanel";
import { dayOf, price } from "./call";
import { useDesk } from "./desk";
import { NEED, needOf, sayOf } from "./multibagger";

const BTN = "flex h-7 items-center justify-center rounded-sm px-3 text-[12px] transition-colors disabled:opacity-50";
const PRIMARY = `${BTN} bg-cta-fill font-medium text-[var(--on-accent)] hover:bg-cta-fill/90`;
const PLAIN = `${BTN} border border-hairline text-fg hover:bg-elevated`;

export default function MultibaggerPanel({ g, pos }: { g: GrowthRow; pos?: PositionCall }) {
  const { multibagger: m, setMultibagger, kite, live } = useDesk();
  const [showMoney] = useShowMoney();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const need = needOf(g, !!pos), tag = NEED[need];
  const act = async (call: Promise<Multibagger>) => {
    setBusy(true); setError("");
    try { setMultibagger(await call); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const all = m?.hand_checks ?? [], byFiling = (k: string) => g.filed[k]?.ok === true, ticked = all.filter((h) => byFiling(h.key) || g.hand.includes(h.key)).length;
  const toggle = (k: string) => act(api.changeMultibagger(g.symbol, { hand: g.hand.includes(k) ? g.hand.filter((x) => x !== k) : [...g.hand, k] }));
  const last = live[g.symbol]?.ltp ?? g.price?.close;
  const first = kite?.account_value ? (kite.account_value * g.full_pct) / 200 : null;
  const firstText = first ? Math.round(first).toLocaleString("en-IN") : "";

  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Multibagger">
      <div>
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[14px] font-semibold">{g.symbol}</span>
          {need !== "held" && <span className={cn("inline-flex h-5 shrink-0 items-center rounded-sm border px-1.5 text-[11px] font-medium", tag.tone)}>{tag.label}</span>}
        </div>
        {g.name && <p className="mt-0.5 text-[12px] leading-snug text-fg-2">{g.name}</p>}
        {need !== "held" && <p className="mt-1.5 text-[13px] leading-snug text-fg">{sayOf(g, need, pos)}</p>}
        {g.note && need !== "dropped" && <p className="mt-1.5 text-[12px] leading-snug text-fg-2">Note: {g.note}</p>}
      </div>

      {need === "buy" && g.price && (
        <dl className="flex flex-col gap-1.5 text-[12px]" aria-label="Order">
          <Row k="First half" v={`${g.full_pct / 2}% of account`} note={first ? `₹${showMoney ? firstText : mask(firstText)}` : undefined} strong />
          <Row k="Price now" v={price(last ?? g.price.close)} />
          <Row k="Stop-loss" v={price(g.price.close * 0.75)} note="−25%" tone="text-bear" />
          <Row k="Target" v="None" />
        </dl>
      )}

      {g.news.length > 0 && <Filings symbol={g.symbol} items={g.news} />}

      {g.stage !== "dropped" && !g.checked && all.length > 0 && (
        <div>
          <h3 className="mb-1 flex items-baseline justify-between text-[12px] font-medium text-fg-2">Checks before you buy<span className="num font-normal text-fg-3">{ticked} of {all.length}</span></h3>
          <ul>
            {all.map((h) => {
              const said = g.filed[h.key];
              return (
                <li key={h.key}>
                  {byFiling(h.key) ? (
                    <div className="flex gap-2 py-1.5">
                      <StatusIcon s="ok" />
                      <span className="text-[12px] leading-snug text-fg">{said.text}<span className="block text-[11px]"><Out href={said.link}>Filing</Out></span></span>
                    </div>
                  ) : (
                    <div className="py-1.5">
                      <label className="flex cursor-pointer items-start gap-2 rounded-sm hover:bg-elevated">
                        <input type="checkbox" checked={g.hand.includes(h.key)} disabled={busy} onChange={() => toggle(h.key)} className="mt-0.5 size-3.5 shrink-0 accent-[var(--accent-cta)]" />
                        <span className="text-[12px] leading-snug text-fg">{h.text}{!said && <span className="block text-[11px] text-fg-3">{h.where}</span>}</span>
                      </label>
                      {said && <p className={cn("mt-0.5 pl-[22px] text-[12px] leading-snug", said.ok === false ? "text-bear" : "text-fg-2")}>{said.text}. <Out href={said.link}>Filing</Out></p>}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="mt-1 flex gap-4 text-[12px]">
            <Out href={`https://www.screener.in/company/${encodeURIComponent(g.symbol)}/`}>Screener page</Out>
            <Out href={`https://www.nseindia.com/get-quotes/equity?symbol=${encodeURIComponent(g.symbol)}`}>NSE page</Out>
          </div>
        </div>
      )}

      {g.stage === "watching" && g.checked && !pos && g.price && <Checks title={`Price on ${dayOf(g.price.day)}`} items={g.price.checks} />}
      {g.figures ? <><Checks title="Results: your screen" items={g.figures.checks.filter((c) => !c.trap)} warn={g.figures.stalled ? "Growth was under 10% two quarters in a row." : undefined} />
        {g.figures.checks.some((c) => c.trap) && <Checks title="Results: a closer look" items={g.figures.checks.filter((c) => c.trap)} />}</>
        : g.stage !== "dropped" && <p className="text-[12px] text-fg-3">Its results have not been read yet.</p>}

      <details className="group">
        <summary className="flex cursor-pointer list-none items-center gap-1 text-[12px] text-fg-2 hover:text-fg">
          <ChevronRight size={12} strokeWidth={1.5} className="transition-transform group-open:rotate-90" />When to sell it
        </summary>
        <ul className="mt-2 flex list-disc flex-col gap-1 pl-4 text-[12px] leading-snug text-fg">{m?.sell.map((s) => <li key={s}>{s}</li>)}</ul>
      </details>

      <div className="flex flex-col gap-2 border-t border-hairline pt-3">
        {error && <p role="alert" className="text-[12px] leading-snug text-bear">{error}</p>}
        <div className="flex gap-2">
          {g.stage === "found" && <button type="button" disabled={busy} onClick={() => act(api.changeMultibagger(g.symbol, { stage: "watching" }))} className={cn(PRIMARY, "flex-1")}>Add to the list</button>}
          {g.stage === "dropped" ? <button type="button" disabled={busy} onClick={() => act(api.changeMultibagger(g.symbol, { stage: "watching" }))} className={cn(PLAIN, "flex-1")}>Put back on the list</button>
            : <button type="button" disabled={busy} onClick={() => act(api.changeMultibagger(g.symbol, { stage: "dropped" }))} className={cn(PLAIN, g.stage === "watching" && "flex-1")}>Drop</button>}
        </div>
      </div>
    </section>
  );
}

const LEVEL = { serious: "bg-bear", good: "bg-bull", minor: "bg-fg-3" } as const;
const when = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

// Filings, newest first. Serious ones stay marked until he has read them.
export function Filings({ symbol, items }: { symbol: string; items: Filing[] }) {
  const { setMultibagger } = useDesk();
  const [failed, setFailed] = useState(false);
  const open = items.some((n) => n.level === "serious" && !n.reviewed);
  const read = () => { setFailed(false); api.reviewedMultibagger(symbol).then(setMultibagger).catch(() => setFailed(true)); };
  return (
    <div>
      <h3 className="mb-1 text-[12px] font-medium text-fg-2">Company news</h3>
      <ul>
        {items.map((n) => {
          const quiet = n.level === "minor" || n.reviewed;
          const body = (
            <>
              <span aria-hidden className={cn("my-0.5 w-[3px] shrink-0 self-stretch rounded-sm", quiet ? "bg-fg-3/40" : LEVEL[n.level])} />
              <span className="min-w-0 flex-1">
                <span className={cn("block text-[12px] leading-snug", quiet ? "text-fg-2" : "font-medium text-fg")}>{n.title}</span>
                {n.text && !quiet && <span className="mt-0.5 line-clamp-3 block text-[11px] leading-snug text-fg-2">{n.text}</span>}
              </span>
              <time dateTime={n.at} className="num shrink-0 text-[11px] text-fg-3">{when(n.at)}</time>
            </>
          );
          return <li key={n.id}>{n.link ? <a href={n.link} target="_blank" rel="noreferrer" className="flex gap-2 rounded-sm py-1.5 transition-colors hover:bg-elevated">{body}</a> : <div className="flex gap-2 py-1.5">{body}</div>}</li>;
        })}
      </ul>
      {open && <button type="button" onClick={read} className={cn(PLAIN, "mt-1.5 w-full")}>I've read it</button>}
      {failed && <p role="alert" className="mt-1 text-[11px] text-bear">Couldn't save that. Try again.</p>}
    </div>
  );
}

function Checks({ title, items, warn }: { title: string; items: GrowthCheck[]; warn?: string }) {
  return (
    <div>
      <h3 className="mb-1 text-[12px] font-medium text-fg-2">{title}</h3>
      {warn && <p className="mb-1 text-[12px] leading-snug text-warn">{warn}</p>}
      <ul>
        {items.map((c) => (
          <li key={c.key} className="flex gap-2 py-1">
            <StatusIcon s={c.ok == null ? "na" : c.ok ? "ok" : "fail"} />
            <span className={cn("text-[12px] leading-snug", c.ok == null ? "text-fg-2" : "text-fg")}>{c.text}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Out({ href, children }: { href: string; children: string }) {
  return <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-cta hover:underline">{children}<ExternalLink size={12} strokeWidth={1.5} /></a>;
}

function Row({ k, v, note, tone, strong }: { k: string; v: string; note?: string; tone?: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline gap-2">
      <dt className="text-fg-2">{k}</dt>
      <dd className="ml-auto flex items-baseline gap-2">
        {note && <span className="num text-[11px] text-fg-3">{note}</span>}
        <span className={cn("num text-fg", strong && "font-semibold", tone)}>{v}</span>
      </dd>
    </div>
  );
}
