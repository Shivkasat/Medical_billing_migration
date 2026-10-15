// Shapes of the Sales Executive JSON API (backend: routers/sales_exec.py, tracker D27) + shared constants.
// Plans / badge / money helpers are the Super Admin ones (same JSON shapes, same legacy formats).
export { money2, statusBadge, type SaPlan as SalesPlan } from "../superadmin/saTypes";

export const SALES_BASE = "/api/sales-exec";
export const SALES_ROOT = "/sales";

export interface SalesUser {
  id: number;
  name: string;
  username: string;
  commission_percent: number;
}

export interface SalesClientRow {
  id: number;
  client_code: string;
  shop_name: string;
  plan_id: number;
  plan_name: string | null;
  status: string;
  is_trial: boolean;
  subscription_expiry: string | null;
  days_until_expiry: number | null;
  is_expired: boolean;
}

export interface SalesClient extends SalesClientRow {
  owner_name: string;
  mobile: string;
  email: string | null;
  address: string | null;
  gst_number: string | null;
  created_at: string | null;
}

export interface SalesPayment {
  id: number;
  payment_date: string | null;
  renewal_date: string | null;
  amount: number;
  plan_id: number;
  plan_name: string | null;
  status: string;
  created_at: string | null;
}

export interface SalesCommissionRow {
  payment_id: number;
  payment_date: string | null;
  client_id: number;
  shop_name: string;
  plan_name: string | null;
  amount: number;
  earned: number;
}

/** Answer of POST /clients/{id}/send-credentials — handed to the credentials page through router state. */
export interface SalesCredentials {
  client: { id: number; shop_name: string; mobile: string };
  owner: { id: number; name: string; username: string };
  credential_message: string;
  whatsapp_url: string;
}
