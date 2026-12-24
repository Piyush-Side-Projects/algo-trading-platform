// The call of the live setup for a stock that isn't held: what to do and with how much money, how the trade ends, and every check.
// The app answers the checks from results and filings; one it could not answer is shown as open, and he can tick it after reading
// the filing. Texts and rules come from backend app/picks.
import { Fragment, useState } from "react";
import { ChevronRight, CircleDashed, ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";
import { api, type PickCheck } from "../api";
import { mask, useShowMoney } from "../format";
import type { Filing } from "../types";
import { Row, StatusIcon } from "./TradePanel";
import { TAG_TONE, dayOf, price as fmt, type Call } from "./call";
import { useDesk } from "./desk";
import { Filings } from "./MultibaggerPanel";
import type { ScanRow } from "./scanner";

const PLAIN = "flex h-7 items-center justify-center rounded-sm border border-hairline px-3 text-[12px] text-fg transition-colors hover:bg-elevated disabled:opacity-50";
const NSE = (symbol: string) => `https://www.nseindia.com/get-quotes/equity?symbol=${encodeURIComponent(symbol)}`;
// The same as WAYS in backend app/picks/exits.py, for a stock without an order.
const WAYS = ["Stop-loss 20% under your buy price.", "Sell if it closes 25% under its best close since you bought.", "Sell after 3 months (60 sessions) if it is not 5% up.", "Sell if its yearly profit stops growing."];

export default function PickPanel({ call, row, filings }: { call: Call; row: ScanRow; filings?: Filing[] }) {
  const { kite, buys } = useDesk();
  const [showMoney] = useShowMoney();
  const rs = (v: number) => { const t = Math.round(v).toLocaleString("en-IN"); return `₹${showMoney ? t : mask(t)}`; };
  const o = call.order, buying = call.action === "buy" && o, cash = kite?.funds?.cash;
  const away = (p: number, from: number) => { const v = ((p - from) / from) * 100; return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(0)}%`; };
  const ends = (
    <ul className="flex list-disc flex-col gap-1 pl-4 text-[12px] leading-snug text-fg marker:text-fg-3">
      {(o?.ways.length ? o.ways : WAYS).map((w) => <li key={w}>{w}</li>)}
      {row.wrongIf && <li>Your decision, if the reason to own it is gone. {row.wrongIf}</li>}
    </ul>
  );
  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Entry call">
      <div>
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-[14px] font-semibold">{row.symbol}</span>
          <span className={cn("inline-flex h-5 shrink-0 items-center rounded-sm border px-1.5 text-[11px] font-medium", TAG_TONE[call.action])}>{call.tag}</span>
        </div>
        {(row.name || row.theme) && <p className="mt-0.5 text-[12px] leading-snug text-fg-2">{row.name}{row.theme && <span className="block text-fg-3">Theme: {row.theme}</span>}</p>}
        {buying && (
          <>
            <p className="mt-3 text-[18px] leading-tight font-semibold text-fg">
              Buy {o.amount != null ? <><span className="num">₹{Math.round(o.amount).toLocaleString("en-IN")}</span> worth</> : `at the open on ${dayOf(o.session)}`}
            </p>
            {o.shares != null && <p className="mt-1 text-[14px] leading-snug font-medium text-fg">{o.shares.toLocaleString("en-IN")} {o.shares === 1 ? "share" : "shares"} at the open on {dayOf(o.session)}</p>}
            {o.shares != null && cash != null && <p className="mt-1 text-[12px] leading-snug text-fg-2">You have <span className="num">{rs(cash)}</span> free on Kite.</p>}
            {o.state === "login" && <p className="mt-1 text-[13px] leading-snug text-fg">Log in to Kite to see how much to buy.</p>}
            <p className="mt-2 text-[13px] leading-snug text-fg">{row.reason}</p>
          </>
        )}
        <p className={cn("mt-1.5 text-[13px] leading-snug", buying ? "text-fg-2" : "text-fg")}>{call.say}</p>
        {o?.state === "paused" && buys?.paused && <Resume />}
      </div>

      {buying && (
        <dl className="flex flex-col gap-1.5 text-[12px]" aria-label="Order">
          {row.ltp > 0 && <Row k="Price now" v={fmt(row.ltp)} />}
          <Row k="Don't pay more than" v={fmt(o.highest)} note={away(o.highest, o.close)} />
          <Row k="Stop-loss" v={fmt(o.stop)} note={away(o.stop, o.price)} tone="text-bear" strong />
          {o.target != null && <Row k="Sell at" v={fmt(o.target)} note={away(o.target, o.price)} tone="text-bull" strong />}
          {o.pct != null && <Row k="Part of your account" v={`${o.pct.toFixed(1)}%`} />}
          {o.risk != null && <Row k="Loss at the stop" v={rs(o.risk)} tone="text-bear" />}
        </dl>
      )}

      {buying ? <div><h3 className="mb-1.5 text-[12px] font-medium text-fg-2">How it ends</h3>{ends}</div> : null}
      {filings?.length ? <Filings symbol={row.symbol} items={filings} /> : null}
      {row.company.length > 0 && <CompanyChecks row={row} />}
      {row.price.length > 0 && <div><h3 className="mb-1 text-[12px] font-medium text-fg-2">Numbers and price</h3><ul>{row.price.map((c) => <CheckLine key={c.key} c={c} />)}</ul></div>}
      {!buying && row.pick && (
        <details className="group">
          <summary className="flex cursor-pointer list-none items-center gap-1 text-[12px] text-fg-2 hover:text-fg">
            <ChevronRight size={12} strokeWidth={1.5} className="transition-transform group-open:rotate-90" />How a trade in it would end
          </summary>
          <div className="mt-2">{ends}</div>
        </details>
      )}
    </section>
  );
}

/** Under an open trade: the company it was bought for. */
export function CompanySection({ row }: { row: ScanRow }) {
  if (!row.company.length) return null;
  return (
    <section className="flex flex-col gap-3 p-3" aria-label="Company">
      {row.wrongIf && <div><h3 className="mb-1 text-[12px] font-medium text-fg-2">Sell by your own decision if</h3><p className="text-[12px] leading-snug text-fg">{row.wrongIf}</p></div>}
      <CompanyChecks row={row} />
    </section>
  );
}

function CompanyChecks({ row }: { row: ScanRow }) {
  const { setScan, refreshAccount } = useDesk();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const tick = async (key: string, on: boolean) => {
    setBusy(key); setError("");
    try { setScan(await api.tickCheck(row.symbol, key, on)); refreshAccount(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(""); }
  };
  return (
    <div>
      <h3 className="mb-1 flex items-baseline justify-between text-[12px] font-medium text-fg-2">Company{row.open > 0 && <span className="font-normal text-warn">{row.open} open</span>}</h3>
      <ul>
        {row.company.map((c) => (
          <CheckLine key={c.key} c={c}>
            {c.sites && (
              <span className="mt-1 grid w-fit grid-cols-[auto_auto] gap-x-4 gap-y-0.5 text-fg-2">
                {c.sites.map((s) => <Fragment key={s.site}><span>{s.site}</span><span className={s.state === "blocked" ? "text-bear" : "text-warn"}>{s.state === "blocked" ? "Blocked" : "Failed"}</span></Fragment>)}
              </span>
            )}
            {c.ok === null ? (
              <span className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <button type="button" disabled={busy === c.key} onClick={() => tick(c.key, true)} className={PLAIN}>I checked it, it&apos;s fine</button>
                <Out href={NSE(row.symbol)}>{c.look ?? "NSE page"}</Out>
              </span>
            ) : c.by === "you" ? <button type="button" disabled={busy === c.key} onClick={() => tick(c.key, false)} className="text-[12px] text-cta hover:underline disabled:opacity-50">Undo</button>
              : c.link ? <Out href={c.link}>Source</Out> : null}
          </CheckLine>
        ))}
      </ul>
      {error && <p role="alert" className="mt-1 text-[12px] leading-snug text-bear">Couldn&apos;t save that. {error}</p>}
    </div>
  );
}

// Passed, failed, or open: an open check is never drawn like a passed one.
function CheckLine({ c, children }: { c: PickCheck; children?: React.ReactNode }) {
  return (
    <li className="flex gap-2 py-1">
      {c.ok === null ? <CircleDashed size={14} strokeWidth={1.5} className="mt-px shrink-0 text-warn" aria-label="open" /> : <StatusIcon s={c.ok ? "ok" : "fail"} />}
      <span className="min-w-0 text-[12px] leading-snug text-fg">{c.text}{children && <span className="block">{children}</span>}</span>
    </li>
  );
}

function Resume() {
  const { refreshAccount } = useDesk();
  const [failed, setFailed] = useState("");
  const go = () => { setFailed(""); api.resumeBuys().then(refreshAccount).catch((e) => setFailed(e.message)); };
  return (
    <>
      <button type="button" onClick={go} className={cn(PLAIN, "mt-2 w-full")}>I&apos;ve looked at why, start buying again</button>
      {failed && <p role="alert" className="mt-1 text-[12px] text-bear">{failed}</p>}
    </>
  );
}

function Out({ href, children }: { href: string; children: string }) {
  return <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-cta hover:underline">{children}<ExternalLink size={12} strokeWidth={1.5} /></a>;
}
