// Shapes of the Super Admin JSON API (backend: routers/superadmin.py, tracker D28 / D29) + small shared helpers.

export interface SaUser {
  id: number;
  username: string;
  email: string | null;
}

export interface SaStats {
  total_clients: number;
  active_clients: number;
  suspended_clients: number;
  trial_clients: number;
  expired_clients: number;
  total_users: number;
  total_products: number;
  total_bills: number;
  today_sales: number;
  monthly_revenue: number;
}

export interface SaPlan {
  id: number;
  name: string;
  price_monthly: number;
  max_users: number | null;
  max_products: number | null;
  max_bills_per_month: number | null;
}

export interface SaClientRow {
  id: number;
  client_code: string;
  shop_name: string;
  owner_name: string;
  mobile: string;
  plan_id: number;
  plan_name: string | null;
  status: string;
  is_trial: boolean;
  subscription_expiry: string | null;
  days_until_expiry: number | null;
  is_expired: boolean;
}

export interface SaClient extends SaClientRow {
  email: string | null;
  address: string | null;
  gst_number: string | null;
  sales_executive_id: number | null;
  sales_executive_name: string | null;
  created_by_type: string | null;
  created_at: string | null;
}

export interface SaPayment {
  id: number;
  payment_date: string | null;
  renewal_date: string | null;
  amount: number;
  plan_id: number;
  plan_name: string | null;
  status: string;
}

export interface SaExec {
  id: number;
  name: string;
  username: string;
  email: string | null;
  mobile: string | null;
  commission_percent: number;
  is_active: boolean;
  created_at: string | null;
  last_login_at: string | null;
}

export interface SaBroadcast {
  id: number;
  title: string;
  message: string;
  audience: string;
  target_client_id: number | null;
  created_at: string | null;
}

export interface SaLog {
  id: number;
  created_at: string | null;
  actor_type: string;
  actor_id: number | null;
  actor_label: string | null;
  action: string;
  target_client_id: number | null;
  details: string | null;
  ip_address: string | null;
}

/** Legacy badge colour of a client status (clients.html: success / secondary / warning; client_detail.html: success / secondary / danger). */
export const statusBadge = (status: string, otherwise: "warning" | "danger"): string =>
  status === "active" ? "success" : status === "suspended" ? "secondary" : otherwise;

/** Legacy Jinja `"%.2f"|format(x)`. */
export const money2 = (n: unknown): string => (Number(n) || 0).toFixed(2);

export const SA_BASE = "/api/superadmin";
export const SA_ROOT = "/superadmin";
