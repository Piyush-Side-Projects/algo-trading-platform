// Light / dark theme. Light is the default; the choice is kept in this browser. index.html applies it before
// the first paint so there is no flash.
import { useEffect, useState } from "react";

export type Theme = "light" | "dark";
const KEY = "theme";

export const currentTheme = (): Theme => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");

export function useTheme(): [Theme, (t: Theme) => void] {
  const [t, setT] = useState<Theme>(currentTheme);
  useEffect(() => {
    const on = () => setT(currentTheme());
    window.addEventListener("theme-change", on);
    return () => window.removeEventListener("theme-change", on);
  }, []);
  return [t, (x: Theme) => {
    document.documentElement.dataset.theme = x;
    localStorage.setItem(KEY, x);
    window.dispatchEvent(new Event("theme-change"));
    import("./settings/store").then((m) => m.saveSettings({ theme: x }));
  }];
}
