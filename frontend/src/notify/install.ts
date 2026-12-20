// "Add to Home Screen" for every phone, tablet and desktop browser.
// Android / desktop Chromium: the browser's own install prompt, kept from `beforeinstallprompt` and shown on tap.
// iPhone / iPad (any browser there): no install prompt exists, so the button opens the share sheet, which holds
// "Add to Home Screen". Other browsers (Firefox, Samsung without the prompt): the button names the browser menu item.
import { useEffect, useSyncExternalStore } from "react";

export type InstallState =
  | "standalone" // running as the Home Screen app right now
  | "installed" // added already, opened in the browser
  | "prompt" // the browser's install prompt is ready
  | "share" // iPhone / iPad: share sheet, then Add to Home Screen
  | "menu"; // no prompt: the browser menu has the item

interface BeforeInstallPrompt extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

const KEY = "homeScreenAdded";
let deferred: BeforeInstallPrompt | null = null;
let related = false;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

export const isIos = () => /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
export const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
export const isTouch = () => isIos() || /Android|Mobi/.test(navigator.userAgent);

// Runs at start-up (main.tsx): the prompt event can fire before React mounts.
export function listenForInstall() {
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferred = e as BeforeInstallPrompt;
    localStorage.removeItem(KEY); // the browser offers it, so it isn't installed (any more)
    emit();
  });
  window.addEventListener("appinstalled", () => {
    deferred = null;
    localStorage.setItem(KEY, "1");
    emit();
  });
  if (isStandalone()) localStorage.setItem(KEY, "1");
  // Chrome on Android can say whether this web app is installed (manifest `related_applications`).
  const nav = navigator as { getInstalledRelatedApps?: () => Promise<unknown[]> };
  nav.getInstalledRelatedApps?.().then((apps) => { related = apps.length > 0; emit(); }).catch(() => undefined);
}

function current(): InstallState {
  if (isStandalone()) return "standalone";
  if (deferred) return "prompt";
  if (related || localStorage.getItem(KEY) === "1") return "installed";
  if (isIos() && typeof navigator.share === "function") return "share";
  return "menu";
}

export function useInstall(): InstallState {
  const state = useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, current);
  useEffect(() => {
    const m = window.matchMedia("(display-mode: standalone)");
    m.addEventListener("change", emit);
    return () => m.removeEventListener("change", emit);
  }, []);
  return state;
}

// Must run from a tap. Returns true when the browser added it (prompt) or the share sheet was opened.
export async function addToHomeScreen(): Promise<boolean> {
  if (deferred) {
    const e = deferred;
    await e.prompt();
    const { outcome } = await e.userChoice;
    deferred = null;
    if (outcome === "accepted") localStorage.setItem(KEY, "1");
    emit();
    return outcome === "accepted";
  }
  if (typeof navigator.share === "function") {
    try { await navigator.share({ title: "Sutra", url: location.origin + "/" }); return true; }
    catch { return false; }
  }
  return false;
}

