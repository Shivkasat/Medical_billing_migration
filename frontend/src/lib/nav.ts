// Navigation of the client portal, copied from the legacy page (templates/client/index.html):
// navbar buttons L117-L121, main tabs L130-L139. `perms` = legacy data-perm (ANY of them; empty = always visible).
//
// ROUTES: the legacy page is one HTML file with JS tabs, so the paths below are new. The "Sales" tab is
// available in History (/history); /sales/* is the Sales Executive portal (tracker D10).

export interface NavTab {
  to: string;
  label: string;
  perms: readonly string[];
  end?: boolean;
}

export const NAV_TABS: readonly NavTab[] = [
  { to: "/", label: "Dashboard", perms: [], end: true },
  { to: "/inventory", label: "Inventory", perms: ["inventory.view"] },
  { to: "/billing", label: "Billing", perms: ["billing.create", "billing.view"] },
  { to: "/print", label: "Print", perms: ["billing.print"] },
  { to: "/history", label: "History", perms: ["billing.view", "purchase.view"] },   // Sales history + Purchase history, each with Edit
  { to: "/ledger", label: "Ledger", perms: ["customer.view", "supplier.view"] },   // Customer + Stockist panes
  { to: "/purchases", label: "Purchases", perms: ["purchase.view"] },
  { to: "/expenses", label: "Expenses", perms: ["expense.view"] },   // module 5: shop expenses -> Net Profit in Reports > Profit
  { to: "/reports", label: "Reports", perms: ["reports.daily", "reports.monthly", "reports.profit", "reports.expiry", "inventory.view"] },   // = every pill of ReportsPage
  { to: "/reminders", label: "Reminders", perms: ["notifications.view"] },   // email invoices + payment reminders
  // Website builder + online orders (routers/storefront_admin.py). Own tab, before Config. Not in the desktop bundle (owner rule D6).
  ...(__MEDVERSE_DESKTOP__ ? [] : [{ to: "/website", label: "Website", perms: ["website.view"] }]),
  // Config = LAST tab (owner's wish). It replaces the old "Suppliers" tab: Manufacturers / Stockists (= suppliers) / Medicines / Customers / Doctors.
  { to: "/config", label: "Config", perms: ["inventory.view", "supplier.view", "customer.view", "doctor.view", "whatsapp.view", "settings.view"] },
];

export interface NavButton {
  to: string;
  label: string;
  perms: readonly string[];
  /** Backend checks TenantUser.is_owner (not a permission code), so only the shop owner is shown this button. */
  ownerOnly?: boolean;
}

// Legacy: Employees & Roles + Audit Logs are separate Flask pages (/employees, /audit-logs).
export const NAV_BUTTONS: readonly NavButton[] = [
  { to: "/employees", label: "Employees & Roles", perms: ["user_management.view"] },
  { to: "/audit-logs", label: "Audit Logs", perms: [], ownerOnly: true },   // routers/audit_logs.py: owner only
  // D37: branches (+ stock transfers). Owner only on the backend (routers/branches.py require_owner); not a permission code.
  { to: "/branches", label: "Branches", perms: [], ownerOnly: true },
];

// Legacy: Settings is a modal (#settingsModal, opened by the navbar gear button, data-perm="settings.view") — Step 8c.
export const SETTINGS_PERMS: readonly string[] = ["settings.view"];

export const DEFAULT_SHOP_NAME = "Mediverese"; // placeholder text of #headerShopName (L112) until /api/settings loads
