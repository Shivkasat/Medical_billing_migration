// Types + small helpers for the Email / Payment Reminders screens (backend: routers/notifications.py).

export interface CustRow {
  phone: string;
  name: string;
  email: string | null;
  email_valid: boolean;
  email_opt_out: boolean;
  total: number;
  invoice_count: number;
  oldest_invoice_date: string;
  days_overdue: number;
  last_reminder_at: string | null;
  reminder_count: number;
  next_reminder_at: string | null;
  status: "opted_out" | "scheduled" | "no_email" | "reminded" | "never_reminded";
}

export interface Totals {
  customers: number;
  balance: number;
  with_email: number;
  missing_email: number;
}

export interface Counts {
  total: number;
  queued: number;
  pending?: number;
  processing?: number;
  sent?: number;
  delivered?: number;
  failed?: number;
  skipped?: number;
  bounced?: number;
  complained?: number;
}

export interface Campaign {
  id: number;
  name: string;
  kind: "manual" | "automation";
  audience: "all" | "selected";
  status: string;
  email: boolean;
  whatsapp: boolean;
  scheduled_at: string | null;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  attach_invoices: boolean;
  templates: Record<string, string>;
  counts?: Counts;
}

export interface LogRow {
  id: number;
  channel: string;
  kind: string;
  status: string;
  to: string | null;
  customer_name: string | null;
  customer_phone: string | null;
  subject: string | null;
  sale_id: number | null;
  campaign_id: number | null;
  attempts: number;
  error: string | null;
  created_at: string | null;
  sent_at: string | null;
  delivered_at: string | null;
}

export interface Estimate {
  customers: number;
  total_outstanding: number;
  with_email: number;
  missing_email: number;
  opted_out: number;
  whatsapp_possible: number;
  requires_confirmation: boolean;
  confirm_threshold: number;
}

export interface ReminderSettings {
  automation_on: boolean;
  channel_email: boolean;
  channel_whatsapp: boolean;
  credit_days: number;
  language: "en" | "hi";
  subject: string;
  greeting: string;
  body: string;
  signature: string;
  attach_invoices: boolean;
  timezone: string;
  send_time: string;
  active_days: number[];
  max_reminders: number;
  min_gap_days: number;
  daily_limit: number;
  quiet_start: string;
  quiet_end: string;
  require_approval: boolean;
}

export interface Rule {
  id: number;
  name: string;
  trigger: "before_due" | "on_due" | "after_due";
  offset_days: number;
  repeat_days: number | null;
  channel: "email" | "whatsapp" | "both";
  enabled: boolean;
  last_run_on: string | null;
  next_check_at: string | null;
}

export const STATUS_BADGE: Record<string, string> = {
  queued: "secondary",
  pending: "secondary",
  processing: "info",
  sending: "info",
  sent: "primary",
  delivered: "success",
  completed: "success",
  failed: "danger",
  bounced: "danger",
  complained: "danger",
  skipped: "warning",
  cancelled: "dark",
  draft: "secondary",
  scheduled: "info",
  awaiting_approval: "warning",
};

export const SKIP_TEXT: Record<string, string> = {
  paid_in_full: "Paid in full",
  no_valid_email: "No valid email",
  opted_out: "Unsubscribed",
  reminded_recently: "Reminded in last 24 h",
  cancelled: "Cancelled",
  shop_inactive: "Shop inactive",
  sandbox: "Test mode (not in allow-list)",
  dry_run: "Dry run",
  email_off: "Email switched off",
  not_configured: "Email not configured",
  whatsapp_window_closed: "WhatsApp 24 h window closed",
  whatsapp_not_connected: "WhatsApp not connected",
  whatsapp_daily_limit: "WhatsApp daily limit",
  no_valid_phone: "No valid phone",
};

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== "" && v !== null && v !== undefined) u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

export const newKey = (): string =>
  typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
