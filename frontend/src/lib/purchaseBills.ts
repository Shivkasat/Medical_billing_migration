// Shapes of the purchase-bill (stockist ledger) JSON: backend routers/purchase_bills.py + core/purchase_bills.py.
// Query keys: ["purchase-bills", ...] (bills list, stockists, ledger). Anything that changes a bill / payment invalidates that prefix + ["purchases"].

export interface PurchaseBillRow {
  id: number;
  supplier_id: number | null;
  supplier_name: string | null;
  invoice_no: string | null;
  bill_date: string | null;
  total: number;
  payment_mode: string | null;
  amount_paid: number;
  balance: number;
  status: "paid" | "partial" | "due" | string;
  notes: string | null;
  created_at: string | null;
}

export interface PurchasePaymentRow {
  id: number;
  bill_id: number;
  amount: number;
  mode: string | null;
  note: string | null;
  paid_at: string | null;
}

export interface StockistRow {
  id: number;
  agency_name: string;
  contact_person: string | null;
  mobile: string | null;
  total_bills: number;
  total_amount: number;
  total_paid: number;
  total_due: number;
}

export interface LedgerLine {
  id: number;
  product_name: string | null;
  batch_no: string | null;
  expiry_date: string | null;
  quantity: number;
  free_qty: number;
  purchase_cost: number | null;
  discount_percent: number;
  gst_percent: number;
}

export interface StockistLedgerEntry extends PurchaseBillRow {
  payments: PurchasePaymentRow[];
  items: LedgerLine[];
}

/** Modes the Payment Mode box offers (first five = the whole bill paid in one go). Split rows use the first five too. */
export const FULL_PAY_MODES = ["Cash", "UPI", "Card", "Bank Transfer", "Cheque"] as const;
