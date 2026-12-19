import { r2 } from "./format";

// Shapes of the sales / payments / customers / drafts JSON (backend core/billing.py `_sale` / `_sitem` / `_spay`,
// routers/customers.py, routers/drafts.py). Query keys are prefixes so one invalidate covers a whole family:
// ["sales"], ["customers"], ["drafts"], ["billing", "invoice-no"].

export interface SaleRow {
  edit_token?: string;
  id: number;
  invoice_no: string;
  sale_date: string | null;
  customer_name: string | null;
  customer_phone: string | null;
  doctor_name?: string | null;   // D34: optional doctor on the bill (older bills = null)
  doctor_reg_no?: string | null;
  subtotal: number | null;
  discount: number | null;
  discount_type: string | null;
  discount_value: number | null;
  gst_percent: number | null;
  gst_amount: number | null;
  gst_by_item?: boolean;
  grand_total: number | null;
  payment_mode: string | null;
  payment_splits?: string | null;
  status: string | null;
  amount_paid: number | null;
  notes: string | null;
}

export interface SaleItemRow {
  id: number;
  sale_id: number;
  product_id: number | null;
  product_name: string;
  imei: string | null;
  barcode: string | null;
  item_gst_percent: number | null;
  taxable_amount?: number | null;
  tax_amount?: number | null;
  hsn_code?: string | null;
  tablets_per_strip?: number | null;
  refundable_quantity?: number;
  quantity: number;
  unit_price: number;
  total_price: number;
}

export interface PaymentRow {
  id: number;
  sale_id: number;
  amount: number;
  mode: string | null;
  note: string | null;
  paid_at: string | null;
}

export interface InvoiceData {
  sale: SaleRow;
  items: SaleItemRow[];
  shop: { name: string; address: string; phone: string };
  payments: PaymentRow[];
  total_paid: number;
  balance: number;
}

export interface Customer {
  customer_name: string;
  customer_phone: string | null;
  total_bills: number;
  total_amount: number;
  total_due: number;
  // Only on rows of GET /api/customers/merged (D34): id = null / source "bills" = made by bills, not saved in Config.
  id?: number | null;
  source?: "saved" | "bills";
  address?: string | null;
  notes?: string | null;
}

export interface LedgerEntry extends SaleRow {
  payments: PaymentRow[];
  total_paid: number;
  balance: number;
}

export interface DraftBill {
  id: number;
  label: string;
  customer_name: string | null;
  customer_phone: string | null;
  items: unknown;
  notes: string | null;
  created_at: string | null;
}

/** Sales-history balance (legacy loadSales, index.html L1735-L1737): amount_paid defaults to the total. */
export function saleBalance(s: Pick<SaleRow, "grand_total" | "amount_paid">): number {
  const grand = s.grand_total || 0;
  const paid = s.amount_paid ?? grand;
  return r2(grand > 0 ? grand - paid : 0);
}

export function gstByRate<T>(items: readonly T[], rateOf: (item: T) => number, taxOf: (item: T) => number) {
  const grouped = new Map<number, number>();
  for (const item of items) {
    const rate = rateOf(item);
    grouped.set(rate, r2((grouped.get(rate) ?? 0) + taxOf(item)));
  }
  return [...grouped.entries()].sort(([a], [b]) => a - b);
}

export function formatMedicineQuantity(quantity: number, tabletsPerStrip?: number | null): string {
  if (!tabletsPerStrip) return String(quantity);
  const strips = Math.floor(quantity / tabletsPerStrip);
  const loose = quantity % tabletsPerStrip;
  return [strips ? `${strips} ${strips === 1 ? "strip" : "strips"}` : "",
          loose || !strips ? `${loose} loose` : ""].filter(Boolean).join(" + ");
}
