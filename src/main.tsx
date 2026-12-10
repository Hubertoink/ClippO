import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import App from "./App";
import "./style.css";
if (import.meta.env.MODE === "browser-portable") {
  const session = new EventSource("/browser-session");
  window.addEventListener("pagehide", () => session.close(), { once: true });
  window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
}
createRoot(document.getElementById("root")!).render(<App />);
