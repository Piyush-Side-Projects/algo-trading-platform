// Trading cockpit: 44px top bar, positions + scanner rail (260px), center workspace, call panel (320px). See DESIGN.md.
import { useEffect, useState } from "react";
import { BookOpenCheck, CandlestickChart, NotebookPen, Wallet } from "lucide-react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { DeskProvider, useDesk } from "./terminal/desk";
import TopBar from "./terminal/TopBar";
import ScannerRail from "./terminal/ScannerRail";
import ChartWorkspace from "./terminal/ChartWorkspace";
import TradePanel from "./terminal/TradePanel";
import KiteView from "./terminal/KiteView";
import JournalView from "./terminal/JournalView";
import CheckInDialog from "./terminal/CheckInDialog";

type View = "chart" | "kite" | "journal";
const VIEWS: { key: View; label: string; icon: typeof CandlestickChart }[] = [
  { key: "chart", label: "Chart", icon: CandlestickChart },
  { key: "kite", label: "Kite account", icon: Wallet },
  { key: "journal", label: "Journal", icon: NotebookPen },
];

// Breakpoints match DESIGN.md: right panel becomes a drawer below 1280px, the scanner below 900px.
function useMinWidth(px: number) {
  const q = `(min-width: ${px}px)`;
  const [ok, setOk] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const on = () => setOk(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, [q]);
  return ok;
}

export default function App() {
  return (
    <TooltipProvider delayDuration={300}>
      <DeskProvider>
        <Cockpit />
      </DeskProvider>
    </TooltipProvider>
  );
}

function Cockpit() {
  const { offline, refreshAccount } = useDesk();
  const [view, setView] = useState<View>("chart");
  const wide = useMinWidth(1280);
  const mid = useMinWidth(900);
  const [leftDrawer, setLeftDrawer] = useState(false);
  const [rightDrawer, setRightDrawer] = useState(false);
  // On iPad widths the rail stays docked only beside the chart; the account and journal views get the full width.
  const leftDocked = mid && (wide || view === "chart"), rightDocked = wide;

  // Gate, tilt, positions and calls: refresh whenever the view changes.
  useEffect(() => { refreshAccount(); }, [view, refreshAccount]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setLeftDrawer(false); setRightDrawer(false); } };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, []);

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <TopBar leftOpen={leftDrawer} rightOpen={rightDrawer} leftDocked={leftDocked} rightDocked={rightDocked}
        onToggleLeft={() => { setLeftDrawer((o) => !o); setRightDrawer(false); }}
        onToggleRight={() => { setRightDrawer((o) => !o); setLeftDrawer(false); }} />

      <div className="relative flex min-h-0 flex-1">
        {(leftDocked || leftDrawer) && (
          <div className={cn("w-[260px] shrink-0 border-r border-hairline", !leftDocked && "absolute inset-y-0 left-0 z-30")}>
            <ScannerRail onPick={() => !leftDocked && setLeftDrawer(false)} />
          </div>
        )}

        <main className="flex min-w-0 flex-1 flex-col">
          <nav aria-label="Workspace" className="flex h-9 shrink-0 items-stretch overflow-x-auto border-b border-hairline bg-panel">
            {VIEWS.map(({ key, label, icon: Icon }) => (
              <button key={key} type="button" onClick={() => { setView(key); setLeftDrawer(false); }} aria-current={view === key ? "page" : undefined}
                className={cn("relative flex shrink-0 items-center gap-1.5 px-2.5 text-[12px] min-[1100px]:px-3 text-fg-2 transition-colors hover:text-fg",
                  view === key && "text-fg after:absolute after:inset-x-2 after:bottom-0 after:h-px after:bg-cta")}>
                <Icon size={14} strokeWidth={1.5} className="hidden min-[1100px]:block" />
                {label}
              </button>
            ))}
          </nav>
          {offline && (
            <div className="flex shrink-0 items-center gap-2 border-b border-bear/40 bg-bear-tint px-3 py-2 text-[12px] text-fg">
              <BookOpenCheck size={14} strokeWidth={1.5} className="text-bear" />
              Can't reach the backend. Start it with <code className="num text-fg-2">uvicorn app.main:app --reload</code> in <code className="num text-fg-2">backend/</code>.
            </div>
          )}
          <div className="min-h-0 flex-1">
            {view === "chart" ? <ChartWorkspace /> : view === "kite" ? <KiteView /> : <JournalView />}
          </div>
        </main>

        {(rightDocked || rightDrawer) && (
          <div className={cn("w-[320px] shrink-0 border-l border-hairline", !rightDocked && "absolute inset-y-0 right-0 z-30")}>
            <TradePanel />
          </div>
        )}

        {((!leftDocked && leftDrawer) || (!rightDocked && rightDrawer)) && (
          <button type="button" aria-label="Close panel" className="absolute inset-0 z-20 bg-canvas/60"
            onClick={() => { setLeftDrawer(false); setRightDrawer(false); }} />
        )}
      </div>
      <CheckInDialog />
    </div>
  );
}
