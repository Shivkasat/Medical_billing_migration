import { useEffect } from "react";
import { BrowserRouter, useLocation, useNavigate } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import StorefrontShell from "./StorefrontShell";
import { publicApi } from "./storeApi";
import type { Route } from "./types";

// Entry of the PUBLIC storefront (booted by main.tsx when the server says this hostname is a shop address).
// URL <-> route:  /  /shop?q=&category=  /product/12  /cart  /checkout  /order/WEB-...?t=<token>  /contact
const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });

function toRoute(path: string, search: string): Route {
  const p = new URLSearchParams(search);
  const seg = path.split("/").filter(Boolean);
  if (seg[0] === "shop") return { name: "catalog", q: p.get("q") ?? undefined, category: p.get("category") ?? undefined };
  if (seg[0] === "product" && /^\d+$/.test(seg[1] ?? "")) return { name: "product", id: Number(seg[1]) };
  if (seg[0] === "cart") return { name: "cart" };
  if (seg[0] === "checkout") return { name: "checkout" };
  if (seg[0] === "order" && seg[1]) return { name: "order", number: decodeURIComponent(seg[1]), token: p.get("t") ?? "" };
  if (seg[0] === "contact") return { name: "contact" };
  return { name: "home" };
}

function toUrl(r: Route): string {
  switch (r.name) {
    case "catalog": { const p = new URLSearchParams(); if (r.q) p.set("q", r.q); if (r.category) p.set("category", r.category); const s = p.toString(); return `/shop${s ? `?${s}` : ""}`; }
    case "product": return `/product/${r.id}`;
    case "cart": return "/cart";
    case "checkout": return "/checkout";
    case "order": return `/order/${encodeURIComponent(r.number)}?t=${encodeURIComponent(r.token)}`;
    case "contact": return "/contact";
    default: return "/";
  }
}

function setMeta(name: string, content: string) {
  let el = document.head.querySelector<HTMLMetaElement>(`meta[name="${name}"]`);
  if (!el) { el = document.createElement("meta"); el.name = name; document.head.appendChild(el); }
  el.content = content;
}

function Routed() {
  const loc = useLocation();
  const nav = useNavigate();
  useEffect(() => {
    // SEO metadata from the published settings (client-side; see STOREFRONT.md limitations for crawler notes).
    void publicApi.home().then((h) => {
      document.title = h.store.meta_title || h.store.store_name;
      setMeta("description", h.store.meta_description || h.store.tagline || "");
    }).catch(() => { document.title = "Store not available"; });
  }, []);
  return <StorefrontShell api={publicApi} route={toRoute(loc.pathname, loc.search)} onNavigate={(r) => nav(toUrl(r))} />;
}

export default function StorefrontApp() {
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter><Routed /></BrowserRouter>
    </QueryClientProvider>
  );
}
