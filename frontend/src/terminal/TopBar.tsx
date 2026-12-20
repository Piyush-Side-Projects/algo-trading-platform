// 44px single-row top bar: symbol, NSE market status, day/week R-loss meter, alert bell, Kite status, account value (hideable), theme, settings.
import { Eye, EyeOff, ListFilter, Moon, PanelRight, PlugZap, Settings, Sun, Unplug } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { mask, money, useShowMoney } from "../format";
import { useTheme } from "../theme";
import AlertBell from "../notify/AlertBell";
import { useDesk } from "./desk";
import { useMarketStatus } from "./market";
import { openSettings } from "../settings/store";

const ICON = { size: 15, strokeWidth: 1.5 } as const;

export default function TopBar({ onToggleLeft, onToggleRight, leftOpen, rightOpen, leftDocked, rightDocked }: {
  onToggleLeft: () => void; onToggleRight: () => void; leftOpen: boolean; rightOpen: boolean; leftDocked: boolean; rightDocked: boolean;
}) {
  const { quotes, symbol, setSymbol, gate, health, offline, funds, kite } = useDesk();
  const [showMoney, setShowMoney] = useShowMoney();
  const [theme, setTheme] = useTheme();
  const q = quotes.find((x) => x.symbol === symbol);
  // Kite is read-only: "live" means today's login is done and orders, positions and fills are being read.
  const kiteLive = !!health?.broker_connected;
  // Kite's net when logged in, else the capital the gate sizes calls from.
  const eqNum = kite?.funds?.net ?? funds?.equity ?? null;
  const equity = eqNum != null ? money(eqNum) : null;

  return (
    <header className="flex h-11 shrink-0 items-center gap-3 border-b border-hairline bg-panel px-3">
      {!leftDocked && <button type="button" onClick={onToggleLeft} aria-label="Toggle scanner" aria-pressed={leftOpen}
        className={cn("grid size-7 place-items-center rounded-sm text-fg-2 transition-colors hover:bg-elevated hover:text-fg", leftOpen && "bg-elevated text-fg")}>
        <ListFilter {...ICON} />
      </button>}

      <label className="flex items-center gap-2">
        <span className="sr-only">Symbol</span>
        <select value={symbol} onChange={(e) => setSymbol(e.target.value)}
          className="h-7 rounded-sm border border-hairline bg-canvas pr-6 pl-2 text-[13px] font-semibold text-fg outline-none focus-visible:border-cta">
          {quotes.length ? quotes.map((x) => <option key={x.symbol} value={x.symbol}>{x.symbol}</option>)
            : <option value={symbol}>{symbol || "No symbols"}</option>}
        </select>
        {q && (
          <span className="num hidden items-baseline gap-2 text-[12px] min-[1100px]:flex">
            <span className="text-fg">{q.ltp.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
            <span className={q.change_pct >= 0 ? "text-bull" : "text-bear"}>{q.change_pct >= 0 ? "+" : ""}{q.change_pct.toFixed(2)}%</span>
          </span>
        )}
      </label>


      <div className="ml-auto flex items-center gap-4">
        <MarketBadge />

        {gate && <LossMeters day={gate.status.day_r} dayLimit={gate.status.daily_limit_r} week={gate.status.week_r} weekLimit={gate.status.weekly_limit_r} />}

        <AlertBell />

        {offline ? (
          <span className="flex h-7 items-center gap-1.5 rounded-sm bg-bear-tint px-2 text-[12px] text-bear"><Unplug {...ICON} />Backend not connected</span>
        ) : (
          <Tooltip>
            <TooltipTrigger asChild>
              {kiteLive ? (
                <span className="flex h-7 items-center gap-1.5 rounded-sm border border-transparent bg-bull-tint px-2 text-[12px] text-bull">
                  <PlugZap {...ICON} /><span className="hidden min-[1100px]:inline">Kite live</span>
                </span>
              ) : (
                <a href={health?.broker_connected === false ? "/api/kite/login" : undefined}
                  className="flex h-7 items-center gap-1.5 rounded-sm border border-hairline px-2 text-[12px] text-fg-2 transition-colors hover:text-fg">
                  <Unplug {...ICON} /><span className="hidden min-[1100px]:inline">Kite not connected</span>
                </a>
              )}
            </TooltipTrigger>
            <TooltipContent side="bottom">
              {kiteLive ? "Reading orders, positions and fills from Kite. Trades are placed by you on Kite."
                : "No Kite login today, so no orders or positions are read. Tap to log in on Zerodha (once a day). The app never places orders."}
            </TooltipContent>
          </Tooltip>
        )}

        <Tooltip>
          <TooltipTrigger asChild>
            <button type="button" onClick={() => setShowMoney(!showMoney)} aria-pressed={showMoney}
              className="flex h-7 items-center gap-1.5 rounded-sm px-2 text-[12px] text-fg-2 transition-colors hover:bg-elevated hover:text-fg">
              {showMoney ? <Eye {...ICON} /> : <EyeOff {...ICON} />}
              <span className="num">₹{equity != null ? (showMoney ? equity : mask(equity)) : ""}</span>
            </button>
          </TooltipTrigger>
          <TooltipContent side="bottom">Account value. Amounts are {showMoney ? "shown" : "hidden"}: think in R, not money.</TooltipContent>
        </Tooltip>

        <Tooltip>
          <TooltipTrigger asChild>
            <button type="button" onClick={() => setTheme(theme === "light" ? "dark" : "light")}
              aria-label={theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
              className="grid size-7 place-items-center rounded-sm text-fg-2 transition-colors hover:bg-elevated hover:text-fg">
              {theme === "light" ? <Moon {...ICON} /> : <Sun {...ICON} />}
            </button>
          </TooltipTrigger>
          <TooltipContent side="bottom">Switch to the {theme === "light" ? "dark" : "light"} theme. Kept in this browser.</TooltipContent>
        </Tooltip>

        <Tooltip>
          <TooltipTrigger asChild>
            <button type="button" onClick={openSettings} aria-label="Settings"
              className="grid size-7 place-items-center rounded-sm text-fg-2 transition-colors hover:bg-elevated hover:text-fg">
              <Settings {...ICON} />
            </button>
          </TooltipTrigger>
          <TooltipContent side="bottom">Settings</TooltipContent>
        </Tooltip>

        {!rightDocked && <button type="button" onClick={onToggleRight} aria-label="Toggle trade panel" aria-pressed={rightOpen}
          className={cn("grid size-7 place-items-center rounded-sm text-fg-2 transition-colors hover:bg-elevated hover:text-fg", rightOpen && "bg-elevated text-fg")}>
          <PanelRight {...ICON} />
        </button>}
      </div>
    </header>
  );
}

// NSE open / pre-open / closed, from the clock and the bundled holiday calendar (no API calls).
function MarketBadge() {
  const m = useMarketStatus();
  const tone = m.phase === "open" ? "bg-bull-tint text-bull" : m.phase === "pre_open" ? "bg-warn-tint text-warn" : "bg-bear-tint text-bear";
  const dot = m.phase === "open" ? "bg-bull" : m.phase === "pre_open" ? "bg-warn" : "bg-bear";
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className={cn("flex h-7 items-center gap-1.5 rounded-sm px-2 text-[12px] font-medium", tone)} aria-label={`${m.label}: ${m.reason}`}>
          <span className={cn("size-1.5 rounded-full", dot)} aria-hidden />
          {m.label}
          <span className="hidden items-center gap-1.5 font-normal opacity-80 min-[1280px]:flex">
            <span className="h-3 w-px bg-current opacity-40" aria-hidden />{m.reason}
          </span>
        </span>
      </TooltipTrigger>
      <TooltipContent side="bottom">
        NSE {m.phase === "open" ? "open" : m.phase === "pre_open" ? "pre-open" : "closed"}: {m.reason}.{m.next ? ` Next session ${m.next} IST.` : ""}
        {!m.calendarKnown && " This year's NSE holiday list isn't in the app yet, so holidays aren't shown."}
      </TooltipContent>
    </Tooltip>
  );
}

// Losses only: how much of the daily / weekly R-loss limit is used. A full bar means the gate blocks new trades.
function LossMeters({ day, dayLimit, week, weekLimit }: { day: number; dayLimit: number; week: number; weekLimit: number }) {
  return (
    <div className="hidden items-center gap-3 min-[760px]:flex">
      <Meter label="Day" r={day} limit={dayLimit} />
      <Meter label="Week" r={week} limit={weekLimit} />
    </div>
  );
}

function Meter({ label, r, limit }: { label: string; r: number; limit: number }) {
  const used = Math.min(1, Math.max(0, -r) / (limit || 1));
  const tone = used >= 1 ? "bg-bear" : used >= 0.66 ? "bg-warn" : "bg-fg-3";
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <div className="flex items-center gap-2" aria-label={`${label} loss ${(-Math.min(0, r)).toFixed(1)}R of ${limit}R limit`}>
          <span className="label text-[10px]">{label}</span>
          <div className="h-1.5 w-14 overflow-hidden rounded-sm bg-elevated">
            <div className={cn("h-full transition-[width]", tone)} style={{ width: `${used * 100}%` }} />
          </div>
          <span className={cn("num text-[11px]", r < 0 ? "text-bear" : r > 0 ? "text-bull" : "text-fg-2")}>
            {r > 0 ? "+" : ""}{r.toFixed(1)}R<span className="text-fg-3">/{limit}R</span>
          </span>
        </div>
      </TooltipTrigger>
      <TooltipContent side="bottom">{label} result {r.toFixed(2)}R. New trades are blocked at −{limit}R.</TooltipContent>
    </Tooltip>
  );
}
