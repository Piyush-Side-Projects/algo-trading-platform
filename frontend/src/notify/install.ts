// "Add to Home Screen" for every phone and desktop browser.
// - Already opened from the Home Screen / installed: nothing to do.
// - Chrome, Edge, Samsung Internet (Android, desktop): the browser hands us an install prompt (beforeinstallprompt),
//   so a button can open it.
// - iPhone / iPad (Safari): no prompt exists; the person uses Share > Add to Home Screen.
// - Others (Firefox etc.): the browser menu's "Install" / "Add to Home screen".
import { useEffect, useState } from "react";

export type InstallState = "installed" | "prompt" | "ios" | "manual";

interface PromptEvent extends Event { prompt: () => Promise<void>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> }

let deferred: PromptEvent | null = null;
let installed = false;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((f) => f());

export const isIos = () => /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const standalone = () => window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;

// Call once at start-up, before the browser fires the event.
export function listenForInstall() {
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); deferred = e as PromptEvent; notify(); });
  window.addEventListener("appinstalled", () => { installed = true; deferred = null; notify(); });
}

export function installState(): InstallState {
  if (installed || standalone()) return "installed";
  if (deferred) return "prompt";
  return isIos() ? "ios" : "manual";
}

// Must run from a tap. Returns the new state.
export async function install(): Promise<InstallState> {
  if (!deferred) return installState();
  const e = deferred;
  deferred = null;
  await e.prompt();
  if ((await e.userChoice).outcome === "accepted") installed = true;
  notify();
  return installState();
}

export function useInstall(): InstallState {
  const [state, setState] = useState(installState);
  useEffect(() => {
    const on = () => setState(installState());
    listeners.add(on);
    return () => { listeners.delete(on); };
  }, []);
  return state;
}
