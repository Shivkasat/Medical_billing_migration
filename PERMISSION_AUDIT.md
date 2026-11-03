# Permission audit (commit e62ab4d)

Catalog: `backend/app/models/tenant.py` (`PERMISSION_CATALOG`, `RETIRED_PERMISSION_CODES`). 12 modules / 41 permissions. **Module 5 (2026-11-03, migration 0023) adds a 13th module: Expense view/create/edit/delete = 45 permissions.**

## Retained (all enforced by a backend route or a UI guard)
Billing view/create/edit/delete/print*/whatsapp_invoice, Inventory view/add/edit/delete, Purchase view/create/return,
Supplier, Customer, Doctor (view/create/edit/delete), Reports daily/monthly/profit/expiry, Settings view/edit,
Backup export/import, User Management view/create/edit/delete, Export use, Notifications view/invoice_email/send/manage,
Expense view/create/edit/delete (routers/expenses.py; Net Profit inside Reports > Profit needs only reports.profit; the Dashboard never shows expenses).
*billing.print is UI-gated only (printing is `window.print()`; there is no server action to protect). `*.view` for
customer/doctor is UI-only: the GET lookups are shared with billing by design.

## Retired (0 backend refs, 0 frontend refs, 0 tests, no matching feature)
reports.expense (expenses not tracked, see core/profit_report.py), repair_module.*, warranty_module.* (only a product
field exists), barcode.use/generate (shared lookup endpoints, intentionally ungated), gst.edit, discount.apply,
price_editing.edit (fields inside billing/inventory), import.use (only backup.import exists).

## "Mismatches" from the task list
branch.create/edit, role.create/delete, employee.*, manufacturer.*, product.delete, sales_exec.*, broadcast.create are
**audit-log action names**, not permission codes - nothing to fix. branches.manage was a frontend-only fake code (Branches
is owner-only via `require_owner`); Audit Logs nav used user_management.view but the API is owner-only. Both now use
`ownerOnly` in `frontend/src/lib/nav.ts` + `RequireOwner`.

## Website / Reminders / Config / Reports pass (UI vs backend)
Backend checked route by route: storefront_admin (settings.view/edit; orders billing.view/create), notifications (view/
invoice_email/send/manage), whatsapp (settings.*), export/backup, config CRUD (inventory/supplier/customer/doctor) - all
consistent, nothing to change. Two UI mismatches fixed: Website "Online orders" tab now needs billing.view (the API did,
the tab did not -> 403 toast); Reports nav tab now shows for reports.expiry / inventory.view (pills existed but the tab hid).

## Own modules for Website / WhatsApp / Reminders (migration 0017 or `python -m scripts.seed`)
Role editor now has: **Website** (view / edit / view online orders / manage online orders), **WhatsApp** (view / edit),
**Reminders** (the old `notifications.*` codes, re-worded). Website used to ride on settings.*, online orders on billing.*,
WhatsApp on settings.*. Converting a web order to a bill needs website.orders_manage AND billing.create.
Nobody loses access: roles holding the old code get the matching new one once, at creation (migration or seed).
Config tab: its panes use Inventory (Manufacturers/Medicines/Categories), Supplier (Stockists), Customer, Doctor, WhatsApp.
**Localhost:** the editor lists what is in the `permissions` table, so run `python -m scripts.seed` (or `alembic upgrade head`) once.

## Not changed - needs your decision
Read endpoints with only `require_client` (documented 1:1 Flask behaviour, PROJECT_DOCS 4.5): `/api/sales*`,
`/api/customers*` (incl. ledger), `/api/reports/low-stock`, `/api/reports/stock-valuation` (cost values),
`/api/dashboard`, `/api/stock-transfers` list, GET products/suppliers/settings/batches. Hidden in the UI but readable by
any logged-in employee via direct API call. Gating them could break billing lookups, so not done blind.
