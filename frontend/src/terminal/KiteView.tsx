// Kite account, read-only: positions, holdings, today's orders and fills. Empty until the Kite login is wired;
// nothing here is made up and nothing is sent to Kite.
import { Unplug } from "lucide-react";
import DataTable, { columnHelper, type ColMeta } from "@/components/DataTable";
import { cn } from "@/lib/utils";
import type { BrokerOrder, BrokerPosition, Fill, Holding } from "../types";
import { useShowMoney } from "../format";
import { useDesk } from "./desk";

const px = (n: number | null | undefined) => (n == null ? "–" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const time = (ts: string | null) => (ts ? new Date(ts).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "–");
const N: ColMeta = { numeric: true };
const sideCell = (s: "BUY" | "SELL") => <span className={s === "BUY" ? "text-bull" : "text-bear"}>{s === "BUY" ? "Buy" : "Sell"}</span>;
const pnlCell = (v: number, show: boolean) => (show ? <span className={v >= 0 ? "text-bull" : "text-bear"}>{px(v)}</span> : <span className="text-fg-3">hidden</span>);

const pc = columnHelper<BrokerPosition>(), hc = columnHelper<Holding>(), oc = columnHelper<BrokerOrder>(), fc = columnHelper<Fill>();

export default function KiteView() {
  const { kite, offline } = useDesk();
  const [showMoney] = useShowMoney();
  const connected = !!kite?.status.connected;
  const empty = connected ? "None today." : "Kite not connected.";

  const positions = [
    pc.accessor("symbol", { header: "Symbol", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
    pc.accessor("product", { header: "Product" }),
    pc.accessor("quantity", { header: "Qty", meta: N }),
    pc.accessor("average_price", { header: "Avg", meta: N, cell: (c) => px(c.getValue()) }),
    pc.accessor("last_price", { header: "LTP", meta: N, cell: (c) => px(c.getValue()) }),
    pc.accessor("pnl", { header: "P&L", meta: N, cell: (c) => pnlCell(c.getValue(), showMoney) }),
  ];
  const holdings = [
    hc.accessor("symbol", { header: "Symbol", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
    hc.accessor("quantity", { header: "Qty", meta: N }),
    hc.accessor("average_price", { header: "Avg", meta: N, cell: (c) => px(c.getValue()) }),
    hc.accessor("last_price", { header: "LTP", meta: N, cell: (c) => px(c.getValue()) }),
    hc.accessor("pnl", { header: "P&L", meta: N, cell: (c) => pnlCell(c.getValue(), showMoney) }),
  ];
  const orders = [
    oc.accessor((o) => o.placed_at ?? "", { id: "time", header: "Time", cell: (c) => time(c.row.original.placed_at) }),
    oc.accessor("symbol", { header: "Symbol", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
    oc.accessor("side", { header: "Side", cell: (c) => sideCell(c.getValue()) }),
    oc.accessor("order_type", { header: "Type" }),
    oc.accessor((o) => `${o.filled_quantity}/${o.quantity}`, { id: "qty", header: "Filled", meta: N }),
    oc.accessor("average_price", { header: "Avg", meta: N, cell: (c) => px(c.getValue()) }),
    oc.accessor("status", { header: "Status", cell: (c) => <span className={cn(c.getValue() === "REJECTED" ? "text-bear" : c.getValue() === "COMPLETE" ? "text-fg" : "text-fg-2")}>{c.getValue().toLowerCase()}</span> }),
  ];
  const fills = [
    fc.accessor((f) => f.filled_at ?? "", { id: "time", header: "Time", cell: (c) => time(c.row.original.filled_at) }),
    fc.accessor("symbol", { header: "Symbol", cell: (c) => <span className="font-medium text-fg">{c.getValue()}</span> }),
    fc.accessor("side", { header: "Side", cell: (c) => sideCell(c.getValue()) }),
    fc.accessor("quantity", { header: "Qty", meta: N }),
    fc.accessor("price", { header: "Price", meta: N, cell: (c) => px(c.getValue()) }),
  ];

  return (
    <div className="h-full overflow-auto p-4">
      <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-[14px] font-semibold">Kite account</h2>
          <p className="max-w-[64ch] text-[12px] text-fg-2">Read-only. You place trades on Kite; new fills show up here, ask for a short check-in and get their management call.</p>
        </div>
        {kite?.funds && <div className="num text-[12px] text-fg-2">Cash <span className="text-fg">₹{px(kite.funds.cash)}</span></div>}
      </header>
      {!connected && (
        <div className="mb-4 flex max-w-[72ch] gap-2.5 rounded-sm border border-hairline bg-panel p-3">
          <Unplug size={16} strokeWidth={1.5} className="mt-0.5 shrink-0 text-fg-3" />
          <div className="text-[12px]">
            <div className="font-medium text-fg">{offline ? "Backend offline" : "Kite not connected"}</div>
            <p className="text-fg-2">{offline ? "Start the backend to read the account." : kite?.status.message ?? "Checking…"} Kite needs your manual login once a day; the app never stores your password or TOTP.</p>
          </div>
        </div>
      )}
      <div className="grid gap-4 min-[1100px]:grid-cols-2">
        <Section title="Positions"><DataTable data={kite?.positions ?? []} columns={positions} rowKey={(r) => `${r.symbol}-${r.product}`} empty={empty} /></Section>
        <Section title="Holdings"><DataTable data={kite?.holdings ?? []} columns={holdings} rowKey={(r) => r.symbol} empty={empty} /></Section>
        <Section title="Orders today"><DataTable data={kite?.orders ?? []} columns={orders} rowKey={(r) => r.order_id} initialSort={[{ id: "time", desc: true }]} empty={empty} /></Section>
        <Section title="Trade history (fills)"><DataTable data={kite?.trades ?? []} columns={fills} rowKey={(r) => r.trade_id} initialSort={[{ id: "time", desc: true }]} empty={empty} /></Section>
      </div>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="min-w-0 rounded-sm border border-hairline bg-panel">
      <h3 className="border-b border-hairline px-3 py-2 text-[12px] font-medium text-fg-2">{title}</h3>
      {children}
    </section>
  );
}
