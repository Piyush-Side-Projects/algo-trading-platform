// The call of the live setup for a stock that isn't held, in the order every call panel has (PanelParts.tsx): name and price, what to
// do, the one buy price to risk and reward, how fast it ran, its zone and stage, why this stock; below them the checklist, how the trade ends and, closed, the readings that decide nothing. The app answers the checks from results and filings; one it could not answer is shown as open, and he can tick it after reading
// the filing. Texts and rules come from backend app/picks.
import { Fragment, useState } from "react";
import { CircleDashed, ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";
import { api, type PickCheck } from "../api";
import { mask, useShowMoney } from "../format";
import type { Filing } from "../types";
import { Background, Head, More, PlanRows, Row, Section, Speed, StatusIcon, Tag, WaitSection, WhereSection, WhySection } from "./PanelParts";
import { TAG_TONE, dayOf, price as fmt, type Call } from "./call";
import { useDesk } from "./desk";
import { Filings } from "./MultibaggerPanel";
import { planFor, waitsFor } from "./plan";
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
  // The same rows for every stock on Opportunity and Radar: the tag, the line under it and the verdict bar say if it is a buy. None on Universe.
  const priced = row.list === "opportunity" || row.list === "radar", plan = priced ? planFor(row, o) : undefined;
  const done = row.company.filter((c) => c.ok).length;
  const ends = o?.ways.length ? o.ways : WAYS;
  return (
    <section className="flex flex-col gap-4 p-3" aria-label="Entry call">
      <Head name={row.symbol} company={row.name} tag={<Tag tone={TAG_TONE[call.action]}>{call.tag}</Tag>} ltp={row.ltp} changePct={row.changePct} />
      {row.list === "radar" ? (
        <WaitSection why={`its profit is up ${Math.round((row.pick?.year ?? 0) * 100)}% in a year and ${done} of ${row.company.length} company checks passed.`} items={waitsFor(row, plan ?? null, row.ltp)} />
      ) : <div>
        {buying && (
          <p className="text-[16px] leading-snug font-semibold text-fg">
            Buy {o.amount != null && o.shares != null ? <><span className="num">₹{Math.round(o.amount).toLocaleString("en-IN")}</span> worth, <span className="num">{o.shares.toLocaleString("en-IN")}</span> {o.shares === 1 ? "share" : "shares"}</> : o.until ? `at ${fmt(o.highest)}` : "at the open"}
          </p>
        )}
        <p className={cn("text-[13px] leading-snug", buying ? "mt-0.5 text-fg-2" : "text-fg")}>
          {buying && o.until ? `Set a buy order (GTT) at ${fmt(o.highest)} on Kite. If it isn't reached by ${dayOf(o.until)}, buy at the open after that.${o.state === "login" ? " Log in to Kite for the share count." : ""}`
            : buying ? `At the open on ${dayOf(o.session)}${o.state === "login" ? ". Log in to Kite for the share count." : ""}` : call.say}
        </p>
        {o?.state === "paused" && buys?.paused && <Resume />}
      </div>}

      {plan !== undefined && <><PlanRows plan={plan} close={row.ltp} until={o?.state === "held" ? null : o?.until}
        risk={o?.risk != null ? <Row k="Loss at the stop" v={rs(o.risk)} note={o.pct != null ? `on ${o.pct.toFixed(1)}% of account` : undefined} tone="text-bear" /> : undefined}
        free={cash != null && <Row k="Free on Kite" v={rs(cash)} />} />
      <Speed signs={row.signs.length ? row.signs : row.reading?.signs ?? []} way={plan?.way} /></>}

      <WhereSection row={row} plan={plan} ltp={row.ltp} />
      <WhySection row={row} ltp={row.ltp} />

      {filings?.length ? <Filings symbol={row.symbol} items={filings} /> : null}
      {row.total > 0 && (
        <Section title="Checklist">
          <div className="flex flex-col gap-3">
            {row.company.length > 0 && <CompanyChecks row={row} />}
            {row.price.length > 0 && <div><h4 className="mb-1 text-[12px] font-medium text-fg-2">Numbers and price</h4><ul>{row.price.map((c) => <CheckLine key={c.key} c={c} />)}</ul></div>}
          </div>
        </Section>
      )}
      {(o || row.pick) && (
        <More title="When to sell it">
          <ul className="flex list-disc flex-col gap-1 pl-4 text-[12px] leading-snug text-fg marker:text-fg-3">
            {ends.map((w) => <li key={w}>{w}</li>)}
            {row.wrongIf && <li>Your decision, if the reason to own it is gone. {row.wrongIf}</li>}
          </ul>
        </More>
      )}
      <Background row={row} ltp={row.ltp} />
    </section>
  );
}

/** Under an open trade: the company it was bought for. */
export function CompanySection({ row }: { row: ScanRow }) {
  if (!row.company.length) return null;
  return (
    <Section title="Checklist">
      <CompanyChecks row={row} />
      {row.wrongIf && <div className="mt-2"><More title="Sell by your own decision if"><p className="text-[12px] leading-snug text-fg">{row.wrongIf}</p></More></div>}
    </Section>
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
