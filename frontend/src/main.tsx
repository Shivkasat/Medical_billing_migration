import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
// Bootstrap comes from npm (bundled), NOT a CDN — so the offline tiers work without internet.
import "bootstrap/dist/css/bootstrap.min.css";
import "./styles.css";
import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { ToastProvider } from "./ui/Toast";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      refetchOnWindowFocus: false,
      // The desktop API runs on this PC or the shop LAN, independent of internet status.
      networkMode: __MEDVERSE_DESKTOP__ ? "always" : "online",
    },
    mutations: {
      networkMode: __MEDVERSE_DESKTOP__ ? "always" : "online",
    },
  },
});

// Website builder: one shared frontend, two UIs. If the server says this hostname is a shop address (shop1.lvh.me,
// a verified custom domain, ...) boot the customer storefront; otherwise the normal billing app. localhost / IPs skip the check.
async function isStorefrontHost(): Promise<boolean> {
  const h = window.location.hostname;
  if (h === "localhost" || h === "127.0.0.1" || h === "[::1]" || /^\d+\.\d+\.\d+\.\d+$/.test(h)) return false;
  try {
    const res = await fetch("/api/storefront/public/host-kind", { credentials: "include" });
    const data = await res.json();
    return data?.kind === "storefront";
  } catch {
    return false;   // any problem = the normal app (never blocks the billing UI)
  }
}

const rootEl = ReactDOM.createRoot(document.getElementById("root")!);

function renderBillingApp() {
  rootEl.render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ToastProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </ToastProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
  );
}

// Desktop bundle: there is no storefront and no host check, the billing app starts at once.
if (__MEDVERSE_DESKTOP__) {
  // S4b: on a LAN Server session watch the connection (a single PC / cloud answers 404 and the monitor switches itself off).
  void import("./lib/lanMonitor.ts").then(({ getLanMonitor }) => {
    const m = getLanMonitor();
    m.start();
    window.addEventListener("online", () => m.nudge());
    document.addEventListener("visibilitychange", () => { if (!document.hidden) m.nudge(); });
  });
  renderBillingApp();
} else {
  void isStorefrontHost().then(async (storefront) => {
    if (storefront) {
      const { default: StorefrontApp } = await import("./storefront/StorefrontApp");
      rootEl.render(<React.StrictMode><StorefrontApp /></React.StrictMode>);
      return;
    }
    renderBillingApp();
  });
}
