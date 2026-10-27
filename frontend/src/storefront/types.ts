export interface StoreSettings {
  theme: "modern_green" | "professional_blue" | "minimal_white";
  layout: "product_grid" | "category_first" | "offers_first";
  store_name: string;
  tagline: string;
  description: string;
  primary_color: string;
  accent_color: string;
  logo_url: string | null;
  banner_urls: string[];
  banner_autoplay: boolean;
  show_banner: boolean;
  show_about: boolean;
  phone: string;
  email: string;
  address: string;
  opening_hours: string;
  whatsapp_enabled: boolean;
  delivery_enabled: boolean;
  pickup_enabled: boolean;
  delivery_fee: string;
  free_delivery_above: string | null;
  min_order_amount: string;
  delivery_note: string;
  pickup_note: string;
  offers_enabled: boolean;
  show_availability: boolean;
  allow_rx_orders: boolean;
  meta_title: string;
  meta_description: string;
}
export interface SfProduct {
  id: number;
  name: string;
  brand: string;
  category: string;
  pack_size: string;
  price: string;
  offer_price: string | null;
  offer_title: string | null;
  availability: "in_stock" | "low_stock" | "out_of_stock";
  max_qty: number;
  requires_prescription: boolean;
  enquiry_only: boolean;
  image_url: string | null;
  discount_pct: number;
}
export interface SfOffer {
  id: number;
  title: string;
  description: string;
  discount_type: "percent" | "amount";
  discount_value: string;
  applies_to: string;
  categories: string[];
  ends_on: string | null;
}
export interface HomeData {
  store: StoreSettings;
  preview: boolean;
  categories: { name: string; count: number; image_url: string | null }[];
  offers: SfOffer[];
  trending: SfProduct[];
  deals: SfProduct[];
  category_rows: { name: string; count: number; products: SfProduct[] }[];
  products: SfProduct[];
  total_products: number;
  page_size: number;
}
export interface ProductPage {
  products: SfProduct[];
  page: number;
  page_size: number;
  total: number;
}
export interface QuoteLine {
  product_id: number;
  name: string;
  pack_size: string;
  quantity: number;
  unit_price: string;
  line_subtotal: string;
  discount_amount: string;
  line_total: string;
  offer_title: string | null;
}
export interface Quote {
  ok: boolean;
  issues: { product_id: number | null; message: string; available?: number }[];
  requires_prescription: boolean;
  lines: QuoteLine[];
  totals: { subtotal: string; discount_total: string; delivery_fee: string; grand_total: string; tax_included: string };
}
export interface OrderInput {
  idempotency_key: string;
  items: { product_id: number; quantity: number }[];
  fulfilment_type: "delivery" | "pickup";
  customer_name: string;
  customer_phone: string;
  delivery_address: string;
  delivery_pincode: string;
  notes: string;
  rx_acknowledged: boolean;
  branch_id?: number;
}
export interface PublicBranch {
  id: number;
  name: string;
  address: string;
  phone: string;
}
export interface BranchList {
  default_branch_id: number;
  branches: PublicBranch[];
}
export interface PlacedOrder {
  created: boolean;
  order_number: string;
  token: string;
  status: string;
  grand_total: string;
  whatsapp_url: string | null;
}
export interface TrackedOrder {
  order_number: string;
  status: string;
  status_label: string;
  fulfilment_type: string;
  created_at: string | null;
  branch?: { name: string; address: string | null; phone: string | null } | null;
  customer_name: string;
  phone_masked: string;
  rejection_reason: string | null;
  can_cancel: boolean;
  requires_prescription: boolean;
  items: { name: string; pack_size: string; quantity: number; unit_price: string; line_total: string; offer_title: string | null }[];
  totals: { subtotal: string; discount_total: string; delivery_fee: string; grand_total: string };
  timeline: { status: string | null; label: string; at: string | null }[];
}
export interface TrackResponse {
  order: TrackedOrder;
  whatsapp_url: string | null;
  store: { name: string; phone: string; address: string; opening_hours: string };
}

/** The data source the storefront UI talks to: the real public API, or the owner's draft preview (read-only). */
export interface StoreApi {
  preview: boolean;
  branches?(): Promise<BranchList>;
  home(): Promise<HomeData>;
  products(p: { q?: string; category?: string; page?: number }): Promise<ProductPage>;
  product?(id: number): Promise<{ product: SfProduct }>;
  quote?(items: { product_id: number; quantity: number }[], fulfilment: "delivery" | "pickup"): Promise<Quote>;
  placeOrder?(body: OrderInput): Promise<PlacedOrder>;
  track?(order_number: string, token: string): Promise<TrackResponse>;
  cancel?(order_number: string, token: string): Promise<{ order: TrackedOrder }>;
  whatsappLink?(body: { items?: { product_id: number; quantity: number }[]; product_id?: number }): Promise<{ url: string }>;
}

export type Route =
  | { name: "home" }
  | { name: "catalog"; q?: string; category?: string }
  | { name: "product"; id: number }
  | { name: "cart" }
  | { name: "checkout" }
  | { name: "order"; number: string; token: string }
  | { name: "contact" };
