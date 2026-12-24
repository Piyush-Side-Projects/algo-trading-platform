// Rules: what the live calls follow, in words written by the backend from the numbers its code uses (app/calls/breakout.py,
// describe), tonight's market check, and how much the test really showed.
import { useEffect, useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { api } from "../api";
import { SutraLoader } from "../brand/SutraMark";
import type { MarketCheck, Strategy } from "../types";
import { dayOf, price } from "./call";
import { useDesk } from "./desk";
import { KV, Panel } from "./ReportView";

const pct = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(1)}%`;
const tone = (n: number) => (n > 0 ? "text-bull" : n < 0 ? "text-bear" : undefined);

export default function RulesView() {
  const { buys, calls } = useDesk();
  const [s, setS] = useState<Strategy | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api.strategy().then(setS).catch((e) => setError(e instanceof Error ? e.message : String(e))); }, []);
  if (error) return <p role="alert" className="p-4 text-[13px] text-bear">Couldn't load the rules. {error}</p>;
  if (!s) return <div className="grid h-full place-items-center"><SutraLoader label="Loading rules" /></div>;
  const old = calls.filter((c) => c.rule === "old").length;
  return (
    <div className="h-full overflow-auto p-4">
      <div className="mx-auto grid max-w-[1120px] items-start gap-4 min-[1000px]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="flex flex-col gap-4">
          <section className="rounded-sm border border-hairline bg-panel px-4 pt-3 pb-4">
            <h2 className="text-[16px] font-semibold text-fg">{s.base.title}</h2>
            <p className="mt-1 text-[13px] text-fg-2">All {s.base.rules.length} must be true on the same evening.</p>
            <Rules items={s.base.rules} />
          </section>
          <section className="rounded-sm border border-hairline bg-panel px-4 pt-3 pb-4">
            <h2 className="text-[16px] font-semibold text-fg">The rules on top</h2>
            {s.on_top.map((g, i) => (
              <div key={g.title} className={cn("mt-3", i > 0 && "border-t border-hairline pt-3")}>
                <h3 className="text-[13px] font-semibold text-fg">{g.title}</h3>
                <Rules items={g.rules} />
              </div>
            ))}
          </section>
        </div>
        <div className="flex flex-col gap-4">
          <Panel title="Market check"><Market m={buys?.market ?? null} note={buys?.note ?? ""} /></Panel>
          <Panel title="What the test showed"><Shown e={s.evidence} /></Panel>
          <Panel title="Trades you already hold">
            <Text>
              {old > 0 ? `${old} open ${old === 1 ? "trade was" : "trades were"} opened before these rules. ` : ""}
              Trades from before these rules keep the stop-loss and plan they had. Only a stock bought on a breakout call is sold by the rules here.
            </Text>
          </Panel>
        </div>
      </div>
    </div>
  );
}

function Rules({ items }: { items: string[] }) {
  return (
    <ul className="mt-2 flex max-w-[72ch] list-disc flex-col gap-1.5 pl-4 text-[13px] leading-relaxed text-fg marker:text-fg-3">
      {items.map((x) => <li key={x}>{x}</li>)}
    </ul>
  );
}

const Text = ({ children }: { children: ReactNode }) => <p className="px-3 py-2.5 text-[13px] leading-relaxed text-fg-2">{children}</p>;

function Market({ m, note }: { m: MarketCheck | null; note: string }) {
  if (!m || m.nifty == null || m.average == null) return <Text>{note || "No evening scan is stored yet."}</Text>;
  return (
    <div className="p-3">
      <p className={cn("text-[14px] font-medium", m.rising ? "text-bull" : m.rising === false ? "text-bear" : "text-warn")}>
        {m.rising ? "New buys allowed" : m.rising === false ? "No new buys" : "Not checked, no new buys"}
      </p>
      <dl className="mt-2 flex flex-col gap-1.5 text-[12px]">
        <KV k="Nifty 50" v={price(m.nifty)} note={m.date ? dayOf(m.date) : undefined} />
        <KV k="Its 50-day average" v={price(m.average)} note={pct((m.nifty / m.average - 1) * 100)} />
      </dl>
      {note && <p className="mt-2 text-[12px] leading-snug text-warn">{note}</p>}
    </div>
  );
}

function Shown({ e }: { e: Strategy["evidence"] }) {
  if (!e) return <Text>The numbers show here once the evening test has run with these rules.</Text>;
  return (
    <div className="p-3">
      <p className="text-[12px] leading-snug text-fg-2">₹1 lakh in Nifty 500 stocks over the last 2 years, after charges.</p>
      <dl className="mt-2 flex flex-col gap-1.5 text-[12px]">
        <KV k="1st year" v={pct(e.first_year_pct)} tone={tone(e.first_year_pct)} />
        <KV k="2nd year" v={pct(e.second_year_pct)} tone={tone(e.second_year_pct)} />
        <KV k="Both years" v={pct(e.return_pct)} tone={tone(e.return_pct)} strong />
        {e.fall_pct != null && <KV k="Largest fall" v={pct(e.fall_pct)} tone="text-bear" />}
        <KV k="Trades" v={String(e.trades)} />
        {e.random_low != null && e.random_middle != null && e.random_high != null &&
          <KV k="Same calls, bought in random order" v={pct(e.random_middle)} note={`${pct(e.random_low)} to ${pct(e.random_high)}`} />}
      </dl>
      <h4 className="mt-3 text-[13px] font-medium text-fg">This is limited evidence</h4>
      <ul className="mt-1 flex list-disc flex-col gap-1 pl-4 text-[12px] leading-relaxed text-fg-2 marker:text-fg-3">
        <li>It was picked from {e.tried} setups on the same 2 years. The best of many always looks better than it is.</li>
        <li>Only today's index stocks are tested. Those that fell out of the index are missing, which flatters the result.</li>
        <li>It has not traded real money yet. The small risk per trade is there for that reason.</li>
      </ul>
    </div>
  );
}
