import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";
import { registerServiceWorker } from "./notify/push";
import { listenForInstall } from "./notify/install";

listenForInstall();
registerServiceWorker();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Hand over from the start-up loader once the app has painted, keeping it up long enough not to flash.
const boot = document.getElementById("boot");
if (boot) {
  const shown = performance.now();
  requestAnimationFrame(() => setTimeout(() => {
    boot.classList.add("done");
    setTimeout(() => boot.remove(), 300);
  }, Math.max(0, 700 - shown)));
}
