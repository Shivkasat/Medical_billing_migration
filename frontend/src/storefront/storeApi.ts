import { ApiError, api } from "../lib/api";
import { getSfBranch, setSfBranch } from "./branch";
import type { BranchList, HomeData, OrderInput, PlacedOrder, ProductPage, Quote, SfProduct, StoreApi, TrackedOrder, TrackResponse } from "./types";

const P = "/api/storefront/public";
const A = "/api/storefront/admin";

function qs(p: Record<string, string | number | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

/** Runs `fn` with the customer's chosen branch; a saved branch the shop has since removed / switched off is forgotten once. */
async function withBranch<T>(fn: (branch: number | undefined) => Promise<T>): Promise<T> {
  const b = getSfBranch();
  try {
    return await fn(b);
  } catch (e) {
    if (b && e instanceof ApiError && e.status === 404 && e.message === "Branch not found.") {
      setSfBranch(undefined);
      return fn(undefined);
    }
    throw e;
  }
}

/** The real, hostname-resolved public API (checkout works). */
export const publicApi: StoreApi = {
  preview: false,
  branches: () => api.get<BranchList>(`${P}/branches`),
  home: () => withBranch((branch) => api.get<HomeData>(`${P}/home${qs({ branch })}`)),
  products: (p) => withBranch((branch) => api.get<ProductPage>(`${P}/products${qs({ ...p, branch })}`)),
  product: (id) => withBranch((branch) => api.get<{ product: SfProduct }>(`${P}/products/${id}${qs({ branch })}`)),
  quote: (items, fulfilment) => withBranch((branch) => api.post<Quote>(`${P}/cart/quote`, { items, fulfilment_type: fulfilment, branch_id: branch ?? null })),
  placeOrder: (body: OrderInput) => withBranch((branch) => api.post<PlacedOrder>(`${P}/orders`, { ...body, branch_id: branch ?? null } as unknown as Record<string, unknown>)),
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
