// App settings saved on the server (DynamoDB), so every device gets the same ones. Theme and hidden amounts are
// also kept in this browser so the page paints right before the API answers; the server copy wins once loaded.
import { useEffect, useState } from "react";

export interface AlertTypes { entries: boolean; management: boolean; fills: boolean; multibagger: boolean; kite_login: boolean; digest: boolean }
export interface AppSettings {
  theme: "light" | "dark"; hide_amounts: boolean; push_enabled: boolean; telegram_enabled: boolean; alerts: AlertTypes;
}

let cache: AppSettings | null = null;
const EVENT = "app-settings";

function applyLocal(s: AppSettings) {
  document.documentElement.dataset.theme = s.theme;
  localStorage.setItem("theme", s.theme);
  localStorage.setItem("showRupeePnl", s.hide_amounts ? "0" : "1");
  window.dispatchEvent(new Event("theme-change"));
  window.dispatchEvent(new Event("rupee-pnl"));
}

export async function loadSettings(): Promise<AppSettings | null> {
  try {
    const r = await fetch("/api/settings");
    if (!r.ok) return null;
    cache = await r.json();
    applyLocal(cache!);
    window.dispatchEvent(new Event(EVENT));
    return cache;
  } catch {
    return null;
  }
}

// Change some settings: applied here at once, then saved. Without a server copy yet (offline), only the browser keeps it.
export async function saveSettings(patch: Partial<AppSettings>): Promise<void> {
  if (!cache) {
    if (patch.theme || patch.hide_amounts !== undefined) applyLocal({ theme: patch.theme ?? (localStorage.getItem("theme") === "dark" ? "dark" : "light"),
      hide_amounts: patch.hide_amounts ?? localStorage.getItem("showRupeePnl") !== "1" } as AppSettings);
    await loadSettings();
    if (!cache) return;
  }
  cache = { ...cache, ...patch, alerts: { ...cache.alerts, ...(patch.alerts ?? {}) } };
  applyLocal(cache);
  window.dispatchEvent(new Event(EVENT));
  await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cache) }).catch(() => {});
}

export function useSettings(): AppSettings | null {
  const [s, setS] = useState<AppSettings | null>(cache);
  useEffect(() => {
    const on = () => setS(cache ? { ...cache } : null);
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  return s;
}

export const openSettings = () => window.dispatchEvent(new Event("open-settings"));
