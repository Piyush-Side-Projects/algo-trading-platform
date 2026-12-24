// Trading cockpit: 44px top bar, positions + scanner rail (260px), center workspace, call panel (320px). See DESIGN.md.
import { useEffect, useState } from "react";
import { CandlestickChart, ChartNoAxesCombined, FlaskConical, LayoutDashboard, ListChecks, NotebookPen, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen, Settings, Wallet } from "lucide-react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { DeskProvider, useDesk } from "./terminal/desk";
import TopBar from "./terminal/TopBar";
import ScannerRail from "./terminal/ScannerRail";
import DashboardView from "./terminal/DashboardView";
import ChartWorkspace from "./terminal/ChartWorkspace";
import TradePanel from "./terminal/TradePanel";
import KiteView from "./terminal/KiteView";
import JournalView from "./terminal/JournalView";
import ReportView from "./terminal/ReportView";
import TestView from "./terminal/TestView";
import RulesView from "./terminal/RulesView";
import CheckInDialog from "./terminal/CheckInDialog";
import SettingsView from "./settings/SettingsPanel";
import { loadSettings } from "./settings/store";

type View = "dashboard" | "chart" | "kite" | "journal" | "report" | "rules" | "test" | "settings";
const VIEWS: { key: View; label: string; icon: typeof CandlestickChart }[] = [
  { key: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { key: "chart", label: "Chart", icon: CandlestickChart },
  { key: "kite", label: "Portfolio", icon: Wallet },
  { key: "journal", label: "Journal", icon: NotebookPen },
  { key: "report", label: "Report", icon: ChartNoAxesCombined },
  { key: "rules", label: "Rules", icon: ListChecks },
  { key: "test", label: "Test", icon: FlaskConical },
  { key: "settings", label: "Settings", icon: Settings },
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
  const { refreshAccount } = useDesk();
  // An alert (push or Telegram) opens on the Chart tab, where its call is.
  const [view, setView] = useState<View>(() => (new URLSearchParams(location.search).has("alert") ? "chart" : "dashboard"));
  const wide = useMinWidth(1280);
  const mid = useMinWidth(900);
  // Left panel (positions + scanner): opened and closed from the button at the start of the workspace tabs; the
  // choice is kept in this browser. From 900px it sits beside the view, below the tabs; narrower, it slides over.
  const [leftOpen, setLeftOpenState] = useState(() => localStorage.getItem("leftPanel") !== "0");
  const setLeftOpen = (v: boolean) => { setLeftOpenState(v); localStorage.setItem("leftPanel", v ? "1" : "0"); };
  const [rightDrawer, setRightDrawer] = useState(false);
  // Call panel: part of the Chart tab only. Docked from 1280px (hide/show kept in this browser), a drawer below.
  const [rightShown, setRightShownState] = useState(() => localStorage.getItem("rightPanel") !== "0");
  const setRightShown = (v: boolean) => { setRightShownState(v); localStorage.setItem("rightPanel", v ? "1" : "0"); };
  const leftDocked = mid, rightDocked = wide;
  const onChart = view === "chart";
  const rightOpen = rightDocked ? rightShown : rightDrawer;
  const toggleRight = () => (rightDocked ? setRightShown(!rightShown) : setRightDrawer((o) => !o));
  // Left panel: Chart tab only, like its button.
  const showLeft = onChart && leftOpen && (leftDocked || !rightDrawer);

  // Gate, tilt, positions and calls: refresh whenever the view changes.
  useEffect(() => { refreshAccount(); }, [view, refreshAccount]);
  useEffect(() => { if (!mid) setLeftOpenState(false); }, [mid]);
  // Server settings (theme, hidden amounts) load once; the bell's "Notification settings" link opens the tab.
  useEffect(() => {
    loadSettings();
    const on = () => setView("settings");
    window.addEventListener("open-settings", on);
    return () => window.removeEventListener("open-settings", on);
  }, []);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setRightDrawer(false); if (!leftDocked) setLeftOpenState(false); } };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [leftDocked]);

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <TopBar />

      <nav aria-label="Workspace" className="flex h-9 shrink-0 items-stretch border-b border-hairline bg-panel">
        {/* Positions + scanner toggle: Chart tab only. Other tabs keep its 40px slot so the tab row never moves. */}
        {onChart ? (
          <button type="button" onClick={() => setLeftOpen(!leftOpen)} aria-label={leftOpen ? "Hide positions and scanner" : "Show positions and scanner"}
            aria-pressed={leftOpen} title={leftOpen ? "Hide positions and scanner" : "Show positions and scanner"}
            className={cn("grid w-10 shrink-0 place-items-center border-r border-hairline text-fg-2 transition-colors hover:bg-elevated hover:text-fg", leftOpen && "text-fg")}>
            {leftOpen ? <PanelLeftClose size={15} strokeWidth={1.5} /> : <PanelLeftOpen size={15} strokeWidth={1.5} />}
          </button>
        ) : <span aria-hidden className="w-10 shrink-0 border-r border-hairline" />}
        <div className="flex min-w-0 items-stretch overflow-x-auto">
          {VIEWS.map(({ key, label, icon: Icon }) => (
            <button key={key} type="button" onClick={() => { setView(key); if (!leftDocked) setLeftOpenState(false); }} aria-current={view === key ? "page" : undefined}
              className={cn("relative flex shrink-0 items-center gap-1.5 px-2.5 text-[12px] min-[1100px]:px-3 text-fg-2 transition-colors hover:text-fg",
                view === key && "text-fg after:absolute after:inset-x-2 after:bottom-0 after:h-px after:bg-cta")}>
              <Icon size={14} strokeWidth={1.5} className="hidden min-[1100px]:block" />
              {label}
            </button>
          ))}
        </div>
        {onChart && (
          <button type="button" onClick={toggleRight} aria-label={rightOpen ? "Hide call panel" : "Show call panel"} aria-pressed={rightOpen}
            title={rightOpen ? "Hide call panel" : "Show call panel"}
            className={cn("ml-auto grid w-10 shrink-0 place-items-center border-l border-hairline text-fg-2 transition-colors hover:bg-elevated hover:text-fg", rightOpen && "text-fg")}>
            {rightOpen ? <PanelRightClose size={15} strokeWidth={1.5} /> : <PanelRightOpen size={15} strokeWidth={1.5} />}
          </button>
        )}
      </nav>

      <div className="relative flex min-h-0 flex-1">
        {showLeft && (
          <div className={cn("flex w-[260px] shrink-0 flex-col overflow-hidden border-r border-hairline bg-panel", !leftDocked && "absolute inset-y-0 left-0 z-30")}>
            <ScannerRail onPick={() => !leftDocked && setLeftOpenState(false)} />
          </div>
        )}

        <main className="flex min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1">
            {view === "dashboard" ? <DashboardView /> : view === "chart" ? <ChartWorkspace /> : view === "kite" ? <KiteView /> : view === "journal" ? <JournalView /> : view === "report" ? <ReportView /> : view === "rules" ? <RulesView /> : view === "test" ? <TestView /> : <SettingsView />}
          </div>
        </main>

        {onChart && rightOpen && (
          <div className={cn("w-[320px] shrink-0 border-l border-hairline", !rightDocked && "absolute inset-y-0 right-0 z-30")}>
            <TradePanel />
          </div>
        )}

        {((!leftDocked && showLeft) || (onChart && !rightDocked && rightDrawer)) && (
          <button type="button" aria-label="Close panel" className="absolute inset-0 z-20 bg-canvas/60"
            onClick={() => { setRightDrawer(false); if (!leftDocked) setLeftOpenState(false); }} />
        )}
      </div>
      <CheckInDialog />
    </div>
  );
}
