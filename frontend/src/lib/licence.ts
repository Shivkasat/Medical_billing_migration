// Desktop licence helpers (local-first step S3c). Pure functions, no React, no flag: node --test loads this file directly.
// The API is backend/app/licensing/router.py (/api/license/*). Only the DESKTOP bundle ever calls it (see App.tsx / AppLayout.tsx).

export interface LicenceStatus {
  success: true;
  state: string;
  writable: boolean;
  message: string;
  action: string | null;
  expires_at?: string | null;
  grace_deadline?: string | null;
  refresh_overdue?: boolean;
  key_environment?: string | null;
  has_shop?: boolean;
  server_configured?: boolean;
}

/** GET /api/license/details (logged in) adds the private parts. Nothing secret is ever in it. */
export interface LicenceDetails extends LicenceStatus {
  tenant_id?: string | null;
  plan?: string | null;
  term?: string | null;
  limits?: Record<string, number>;
  starts_at?: string | null;
  issued_at?: string | null;
  offline_grace_days?: number | null;
  last_refresh_ok_at?: string | null;
  last_error?: string | null;
  detail?: string | null;
}

export const STATE_LABEL: Record<string, string> = {
  valid: "Valid",
  unlicensed: "Not activated",
  not_started: "Not started yet",
  expired: "Expired",
  grace_exceeded: "Could not be checked online for too long",
  revoked: "Withdrawn by the vendor",
  deactivated: "This computer was deactivated",
  reactivation_needed: "Activate again",
  wrong_tenant: "Belongs to another shop",
  clock_rollback: "Computer clock is wrong",
  tampered: "Licence file not trusted",
};

export const ACTION_HINT: Record<string, string> = {
  activate: "Enter the licence key and activate again.",
  renew: "Renew the licence with your vendor, then press “Check now”.",
  connect_internet: "Connect this computer to the internet, then press “Check now”.",
  fix_clock: "Correct the date and time of this computer (turn on automatic time), then press “Check now”.",
  contact_support: "Contact your vendor.",
};

export type BannerLevel = "danger" | "warning" | "info";
export interface Banner {
  level: BannerLevel;
  text: string;
}

const DAY = 86_400_000;

/** Whole days from `now` until `iso` (negative when past); null when `iso` is missing or not a date. */
export function daysUntil(iso: string | null | undefined, now: Date = new Date()): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  return Math.floor((t - now.getTime()) / DAY);
}

/**
 * The strip at the top of every screen. Not valid = red and says that the shop is READ-ONLY (billing is blocked, reports still work).
 * Valid but the daily check is overdue = yellow with the days left. A development key set = blue (never meant for customers).
 */
export function bannerFor(s: LicenceStatus | undefined | null, now: Date = new Date()): Banner | null {
  if (!s) return null;
  if (!s.writable) {
    const hint = s.action ? ` ${ACTION_HINT[s.action] ?? ""}` : "";
    return { level: "danger", text: `Read-only mode: ${s.message}${hint}`.trim() };
  }
  if (s.refresh_overdue) {
    const left = daysUntil(s.grace_deadline, now);
    const tail = left === null ? "" : left <= 0 ? " Billing stops today." : ` Billing continues for ${left} more day${left === 1 ? "" : "s"}.`;
    return { level: "warning", text: `The licence could not be checked online for a while.${tail} Connect to the internet.` };
  }
  if (s.key_environment && s.key_environment !== "prod") {
    return { level: "info", text: `Development licence keys (${s.key_environment}). Not for customers.` };
  }
  return null;
}

/** First run = no shop in this database yet: the activation page creates it. */
export function needsFirstRun(s: LicenceStatus | undefined | null): boolean {
  return !!s && s.has_shop === false;
}

/** What the person typed -> what is sent (the server is forgiving too; this only trims and upper-cases). */
export function normaliseKey(raw: string): string {
  return raw.trim().replace(/\s+/g, "").toUpperCase();
}

export interface ShopForm {
  licenseKey: string;
  shopName: string;
  ownerName: string;
  mobile: string;
  username: string;
  password: string;
  password2: string;
  email: string;
}

export const EMPTY_SHOP_FORM: ShopForm = {
  licenseKey: "", shopName: "", ownerName: "", mobile: "", username: "", password: "", password2: "", email: "",
};

/** Same rules as backend/app/licensing/localshop.py ShopInput.validate (the server checks again). Returns field -> message. */
export function validateShopForm(f: ShopForm): Partial<Record<keyof ShopForm, string>> {
  const e: Partial<Record<keyof ShopForm, string>> = {};
  if (normaliseKey(f.licenseKey).length < 10) e.licenseKey = "Enter the licence key you received.";
  if (f.shopName.trim().length < 2) e.shopName = "Shop name is required.";
  else if (f.shopName.trim().length > 200) e.shopName = "Shop name is too long.";
  if (f.ownerName.trim().length < 2) e.ownerName = "Owner name is required.";
  if (f.mobile.trim().length < 6) e.mobile = "Mobile number is required.";
  else if (f.mobile.trim().length > 20) e.mobile = "Mobile number is too long.";
  if (!/^[A-Za-z0-9_.@-]{3,60}$/.test(f.username.trim())) e.username = "Username: 3 or more letters, digits or . _ - @ (no spaces).";
  if (f.password.length < 8) e.password = "Password must have at least 8 characters.";
  if (f.password2 !== f.password) e.password2 = "The two passwords are not the same.";
  if (f.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email.trim())) e.email = "This email address does not look right.";
  return e;
}

/** Body of POST /api/license/activate for a first install. */
export function activationBody(f: ShopForm): { license_key: string; shop: Record<string, string> } {
  const shop: Record<string, string> = {
    shop_name: f.shopName.trim(), owner_name: f.ownerName.trim(), mobile: f.mobile.trim(), username: f.username.trim(), password: f.password,
  };
  if (f.email.trim()) shop.email = f.email.trim();
  return { license_key: normaliseKey(f.licenseKey), shop };
}
