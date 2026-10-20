import { api } from "../lib/api";
import type { HomeData, OrderInput, PlacedOrder, ProductPage, Quote, SfProduct, StoreApi, TrackedOrder, TrackResponse } from "./types";

const P = "/api/storefront/public";
const A = "/api/storefront/admin";

function qs(p: Record<string, string | number | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

/** The real, hostname-resolved public API (checkout works). */
export const publicApi: StoreApi = {
  preview: false,
  home: () => api.get<HomeData>(`${P}/home`),
  products: (p) => api.get<ProductPage>(`${P}/products${qs(p)}`),
  product: (id) => api.get<{ product: SfProduct }>(`${P}/products/${id}`),
  quote: (items, fulfilment) => api.post<Quote>(`${P}/cart/quote`, { items, fulfilment_type: fulfilment }),
  placeOrder: (body: OrderInput) => api.post<PlacedOrder>(`${P}/orders`, body as unknown as Record<string, unknown>),
  track: (order_number, token) => api.post<TrackResponse>(`${P}/orders/track`, { order_number, token }),
  cancel: (order_number, token) => api.post<{ order: TrackedOrder }>(`${P}/orders/cancel`, { order_number, token }),
  whatsappLink: (body) => api.post<{ url: string }>(`${P}/whatsapp-link`, body as Record<string, unknown>),
};

/** Owner preview of the DRAFT: read-only, nothing can be ordered. */
export const previewApi: StoreApi = {
  preview: true,
  home: () => api.get<HomeData>(`${A}/preview/home`),
  products: (p) => api.get<ProductPage>(`${A}/preview/products${qs(p)}`),
};
