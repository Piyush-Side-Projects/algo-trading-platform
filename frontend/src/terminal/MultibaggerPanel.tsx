// Call panel for a stock on the Multibagger list, in the order every call panel has: name, signal and status, what it waits for,
// prices with target and reward to risk, phase, chart analysis; then its filings, his own checks, and its results closed away. Texts and rules come from backend app/growth.
import { useState } from "react";
import { ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { mask, useShowMoney } from "../format";
import type { Filing, GrowthRow, Multibagger, PositionCall } from "../types";
import { ChartAnalysis, CheckList, Head, More, PlanRows, Row, Section, StatusIcon, Tag } from "./PanelParts";
import { price } from "./call";
import { LONG_EXTENSION, MULTIBAGGER_STOP, planOf } from "./plan";
import type { ScanRow } from "./scanner";
import { useDesk } from "./desk";
import { NEED, needOf, sayOf } from "./multibagger";

const BTN = "flex h-7 items-center justify-center rounded-sm px-3 text-[12px] transition-colors disabled:opacity-50";
const PRIMARY = `${BTN} bg-cta-fill font-medium text-[var(--on-accent)] hover:bg-cta-fill/90`;
const PLAIN = `${BTN} border border-hairline text-fg hover:bg-elevated`;

export default function MultibaggerPanel({ g, pos, row }: { g: GrowthRow; pos?: PositionCall; row?: ScanRow }) {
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
  const last = live[g.symbol]?.ltp ?? g.price?.close ?? row?.ltp ?? 0;
  const first = kite?.account_value ? (kite.account_value * g.full_pct) / 200 : null;
  const firstText = first ? Math.round(first).toLocaleString("en-IN") : "";
  const screen = g.figures?.checks.filter((c) => !c.trap) ?? [], closer = g.figures?.checks.filter((c) => c.trap) ?? [];
  const good = screen.filter((c) => c.ok).length, weak = [...screen, ...closer].filter((c) => c.ok === false);
  const priceMissing = g.stage === "watching" && g.checked && !pos ? g.price?.checks.filter((c) => !c.ok) ?? [] : [];
  const at = g.price ? (need === "buy" ? g.price.close : g.price.beat) : row?.beat ?? null;
  const open = all.length - ticked;
  const waits = need === "waiting" && g.price ? `A close above ₹${price(g.price.beat)} on high volume.`
    : need === "check" ? `${open ? `Your ${open} open ${open === 1 ? "check" : "checks"} below` : "Your checks below"}${weak.length ? ", and a look at what is weak in its results" : ""}. Buy alerts start when all are ticked.`
    : sayOf(g, need, pos);
  const plan = pos || g.stage === "dropped" ? null
    : planOf(row?.reading ?? null, at, at === null ? "" : need === "buy" ? `Around ${price(at)}` : `Above ${price(at)}`, last, (p) => p * (1 - MULTIBAGGER_STOP), LONG_EXTENSION);

  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Multibagger">
      {!pos && <Head name={g.symbol} company={g.name} tag={<Tag tone={tag.tone}>{tag.label}</Tag>}
        signal={screen.length ? `Multibagger signal: ${good} of ${screen.length} results checks passed` : "Multibagger signal: results not read yet"} />}
      {pos ? need === "review" && <p className="text-[13px] leading-snug text-fg">{sayOf(g, need, pos)}</p> : (
        <div>
          <h3 className="text-[13px] font-semibold text-fg">{need === "waiting" || need === "check" || need === "review" ? "Waiting for" : "What to do"}</h3>
          <p className="mt-0.5 text-[13px] leading-snug text-fg">{waits}</p>
          {priceMissing.length > 0 && <div className="mt-1.5"><CheckList items={priceMissing} /></div>}
          {g.note && need !== "dropped" && <p className="mt-1.5 text-[12px] leading-snug text-fg-2">Note: {g.note}</p>}
        </div>
      )}

      {plan && <PlanRows plan={plan} ltp={last} long extra={need === "buy" && (
        <Row k="First half" v={`${g.full_pct / 2}% of account`} note={first ? `₹${showMoney ? firstText : mask(firstText)}` : undefined} strong />
      )} />}

      {g.news.length > 0 && <Filings symbol={g.symbol} items={g.news} />}

      {g.stage !== "dropped" && !g.checked && all.length > 0 && (
        <div>
          <h3 className="mb-1 flex items-baseline justify-between text-[13px] font-semibold text-fg">Checks before you buy<span className="num font-normal text-fg-3">{ticked} of {all.length}</span></h3>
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

      {row && g.stage !== "dropped" && <ChartAnalysis row={row} ltp={last} tested={false} />}

      {g.stage !== "dropped" && (
        <Section title="Results">
          {g.figures?.stalled && <p className="mb-1 text-[12px] leading-snug text-warn">Growth was under 10% two quarters in a row.</p>}
          {!g.figures ? <p className="text-[12px] text-fg-3">Its results have not been read yet.</p>
            : weak.length > 0 ? <CheckList items={weak} /> : <p className="text-[13px] text-fg">Nothing weak found.</p>}
          {g.figures && <div className="mt-2 flex flex-col gap-2">
            <More title={`Your screen, all ${screen.length} checks`}><CheckList items={screen} /></More>
            {closer.length > 0 && <More title={`A closer look, all ${closer.length} checks`}><CheckList items={closer} /></More>}
          </div>}
        </Section>
      )}
      <More title="When to sell it"><ul className="flex list-disc flex-col gap-1 pl-4 text-[13px] leading-snug text-fg">{m?.sell.map((x) => <li key={x}>{x}</li>)}</ul></More>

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
      <h3 className="mb-1 text-[13px] font-semibold text-fg">Company news</h3>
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

function Out({ href, children }: { href: string; children: string }) {
  return <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-cta hover:underline">{children}<ExternalLink size={12} strokeWidth={1.5} /></a>;
}
