# DATA_CATEGORIES - Cloud Sync classification of every table

Written in step S1 (docs only) on 10 Nov 2026 from the real models in `backend/app/models` (alembic head 0023). **58 tables, all classified** (the S1 acceptance rule). Cloud mode behaviour is unchanged by this document.

## 1. How to read this

| Category | Meaning | Travels how |
|---|---|---|
| **synced-ledger** | A business fact that happened once (a sale, a payment, a purchase). Never edited in place. | Immutable events in the outbox. No merge. A correction is a new compensating event. |
| **synced-master** | Shared reference data that people edit (products, customers, branches). | Per-field version + deterministic merge + a `sync_conflicts` row when two devices changed the same field. |
| **local-only** | Belongs to this device or this install. Never leaves it, or is identical on every device by construction (seed data). | Not synced. |
| **cloud-only** | SaaS or cloud-service tables (portals, storefront, website builder, WhatsApp bot). The table still EXISTS in a desktop database because every install runs the same Alembic migrations, but it stays empty and its routers are not registered in desktop modes (D6, flag not delete). | Not synced, not used. |

Totals: synced-ledger 9, synced-master 10, local-only 15, cloud-only 24 = 58.

Rule that overrides the table: **stock and money are never last-write-wins** (D4). Stock counters (`products.stock_qty`, `branch_stock.qty`, `product_batches.qty_remaining`) are caches recomputed from `inventory_movements`; they are never part of a sync payload.

## 2. Facts from the code that shape the rules

- All primary keys are auto-increment integers, so two devices WILL both create id 1. Synced tables get a `sync_uuid` (S5a); foreign keys inside sync payloads are expressed as sync_uuids, never as integer ids.
- **Refunds have no table.** `routers/refunds.py` inserts a new negative `sales` row numbered `REF-YYYYMMDD-NNNN` (+ `sale_items`) and adds stock back. D9's word "refunds" therefore means `sales` rows whose invoice_no starts with `REF-`.
- `sales.amount_paid/status/profit` and `purchase_bills.amount_paid/status` are stored but derived from the payment rows. They are recomputed on apply, never copied from another device.
- Customer dues are not stored on `customers`; they are computed from sales and payments, so there is no balance to merge.
- Products, suppliers and customer names have weak or no unique constraints (`products` none; `suppliers` none), so two offline PCs can create duplicates. These are flagged, not silently merged.
- Every install lazily creates a default branch `MAIN` (`core/branches.py ensure_default_branch`). Two independent PCs will each create one; they must be mapped to one sync identity at device registration.
- Sessions are signed cookies (`core/session.py`), not rows. Nothing about sessions is in the database, so nothing about sessions syncs.
- The JSON backup (`/api/backup/export`, version 3) covers only settings, suppliers, products, purchases, sales, sale_items, sale_payments, draft_bills. It does NOT contain batches, branch_stock, customers, doctors, purchase bills/payments/returns, expenses, branches or users. It is not a backup for the desktop product; `pg_dump` is (S2b).

## 3.1 synced-ledger (9)

| Table | Model file | Identity across devices | Merge rule | Reason / notes |
|---|---|---|---|---|
| `stock_transfers` | branch.py | sync_uuid | None. One event, two movements (out of from_branch, into to_branch). | Inter-branch stock audit; today also moves branch_stock. |
| `expenses` | business.py | sync_uuid | None. Append-only; edit or delete = void event + new event (compensating). | Money out. routers/expenses.py has PUT (edit) and DELETE today; in sync mode both must become void/compensating events (S5d). |
| `purchase_bills` | business.py | (device_code, purchase-bill number); sync_uuid | None. Append-only `purchase.bill_created`. `amount_paid` and `status` derived from purchase_payments. Edit (routers/purchase_edit.py) = compensating event. | Money owed to a stockist. |
| `purchase_payments` | business.py | sync_uuid | None. Append-only `purchase.payment_added`. | Money paid to a stockist. |
| `purchase_returns` | business.py | sync_uuid; credit_note_no is per device | None. Append-only; writes a `purchase_return` movement (stock out). | Stock out to supplier + credit value. |
| `purchases` | business.py | sync_uuid, linked to its bill | Travels inside the bill event (or alone for legacy bill-less lines). Each line also writes a `purchase` ledger movement. | Stock-in lines (qty, free_qty, cost, batch). |
| `sale_items` | business.py | sync_uuid, always inside its sale event | Travels inside the sale event; never merged on its own. | Cost/price snapshot per line (product_name, unit_price, purchase_price, batch_no). Must stay as it was sold. |
| `sale_payments` | business.py | sync_uuid | None. Append-only `sale.payment_added`. Order by paid_at (UTC) then device code only for display. | Money received. `sales.amount_paid` = sum of these rows. |
| `sales` | business.py | (device_code, invoice_no); sync_uuid | None. Append-only event `sale.created`. A REF- row (refund) is a sale row with negative amounts and is its own event `sale.refunded`. Duplicate delivery rejected by event_uuid and by (device_code, invoice_no). `amount_paid`, `status`, `profit` are derived, recomputed on apply, never trusted from the payload. An edit (routers/sale_edit.py) becomes a compensating event, never an overwrite. | Money. Refunds are NOT a separate table: they are negative `sales` rows (verified in routers/refunds.py). |

## 3.2 synced-master (10)

| Table | Model file | Identity across devices | Merge rule | Reason / notes |
|---|---|---|---|---|
| `branches` | branch.py | (code) natural key; sync_uuid | Merge by code. IMPORTANT: every install lazily creates its own default branch (code MAIN) in core/branches.py ensure_default_branch, so two devices WILL both create MAIN. The device-registration step must map all MAIN rows to ONE sync identity (S5a/S5d). Exactly one is_default per shop. Rows are never deleted, only deactivated. | unique (client_id, code) and (client_id, name). Plan limit max_branches comes from the licence in desktop modes. |
| `customers` | business.py | mobile (unique per shop, required, stored as typed) | Merge by exact mobile string. Same mobile on two devices = one customer; name/address/notes by per-field version + conflict log. Dues are NOT stored on the row: they are computed from sales, so there is no balance to merge. | unique (client_id, mobile). |
| `doctors` | business.py | registration_no when filled (UPPER-case), else sync_uuid only | Merge by registration_no; rows without one are never auto-merged (flag possible duplicates by name+mobile). | unique (client_id, registration_no); blank stored as NULL. |
| `manufacturers` | business.py | code (unique per shop) | Merge by code; other fields per-field version. | unique (client_id, code). |
| `product_batches` | business.py | (product, branch, batch_no) natural key; sync_uuid | Same natural key from two devices = the same batch. Identity fields (expiry_date, mrp, purchase_price, gst) must agree; if they differ, keep both values, raise a conflict, do NOT pick silently (expiry is safety-relevant). `qty_received` is set by the purchase event; `qty_remaining` is DERIVED from the ledger (EXCLUDED from payload). | D9 lists batches as synced. Batch quantity is a cache, batch identity is master data. unique (client_id, product_id, branch_id, batch_no). |
| `products` | business.py | sync_uuid; duplicate hint = barcode, else lower(name)+pack_size | Per-field version. Concurrent change of the same field on two devices: later UTC timestamp wins, tie -> lower device code, AND a row in sync_conflicts. Price changes are flagged for owner review. Two products created offline with the same barcode/name are flagged and merged by an explicit owner action (rule to be written in DECISIONS.md at S5d). EXCLUDED from payload: `stock_qty`, `latest_batch_no`, `latest_expiry_date` (derived from the ledger / batches). | No unique constraint exists on products today (only an index on client), so duplicates are possible. No updated_at today: S5a must add one. |
| `shop_settings` | business.py | key (allow-list: shopName, shopAddress, shopPhone) | Per-key last-writer-wins by UTC timestamp, with conflict log. Only the three keys in core/shop.py SHOP_SETTING_KEYS exist today. | Printed on every invoice, so it should be identical on every device. Not money, so LWW is acceptable here. Any future device-local key must be excluded by the allow-list. |
| `suppliers` | business.py | sync_uuid; duplicate hint = gst_number, else lower(agency_name)+mobile | Per-field version + conflict log; possible duplicates flagged for an explicit owner merge. | No unique constraint today (only `agency_name`), so duplicates are likely after two offline PCs. |
| `product_categories` | category.py | (name, case-insensitive) | Merge by name. EXCLUDED: `image_asset_id`, `show_on_website` (storefront only). | unique (client_id, name). |
| `customer_contacts` | notifications.py | phone (unique per shop) | Opt-out is sticky: email_opt_out = OR of all devices; cleared only by an explicit later opt-in event. Other fields per-field version. | Consent must never be lost by a merge. Used by the email reminder feature (cloud gateway in desktop modes). |

## 3.3 local-only (15)

| Table | Model file | Rule | Reason / notes |
|---|---|---|---|
| `branch_stock` | branch.py | Not synced. Derived cache = sum of ledger movements per (product, branch); recomputed from the ledger after every apply (S5c) and checked by the integrity check (S5a). | Overwritten counter; syncing it would lose updates. This is the reason inventory_movements must exist. |
| `user_branches` | branch.py | As roles. | Depends on tenant_users. |
| `draft_bills` | business.py | Not synced. | D9: drafts are device-local work in progress (items_json, label). |
| `notification_logs` | notifications.py | Not synced. | D9. Send log (idempotency keys are per device). |
| `reminder_campaigns` | notifications.py | Not synced. | D9. Outbound mail queue state of this device. |
| `reminder_recipients` | notifications.py | Not synced. | D9. Queue rows. |
| `reminder_rules` | notifications.py | Not synced. | D9. |
| `reminder_settings` | notifications.py | Not synced. | D9: reminder/email configuration is device-local. |
| `clients` | platform.py | Not synced. In desktop modes this is ONE singleton row (the local shop), created at first run and mapped to the licence tenant id (S3b). In cloud mode it is the tenant table. The sync server has its own tenant tables (S5b). | `clients.id` is the tenant key on every row, so it cannot be a synced row. |
| `subscription_plans` | platform.py | Not synced. Desktop: one seeded row only to satisfy clients.plan_id; real limits (users, branches, devices) come from the signed licence (S3b). | SaaS billing plan model. |
| `permissions` | tenant.py | Not synced. Catalogue created by migration 0001 and adjusted by 0016-0018; identical on every device because every device runs the same migrations. | Static catalogue. |
| `role_permissions` | tenant.py | As roles. | As roles. |
| `roles` | tenant.py | Not synced in v1. Each device has its own roles (system roles are re-created identically by migrations/provisioning). | Open question Q7: do staff logins have to be the same on every PC? If yes these four tables become synced-master and password hashes would travel through the cloud. |
| `tenant_audit_logs` | tenant.py | Not synced (v1). Each device keeps its own log; sync events carry device_id so who/where can be traced from the cloud event log. | D9: audit logs not synced by default. Open question Q8 (should the owner see all devices' audit trail in one place?). |
| `tenant_users` | tenant.py | As roles. Never sync password_hash without an explicit owner decision (Q7). | Staff accounts and password hashes. |

## 3.4 cloud-only (24)

| Table | Model file | Reason |
|---|---|---|
| `broadcasts` | platform.py | Super Admin announcements. |
| `payments` | platform.py | SaaS SUBSCRIPTION payments by a shop to Medverse (not customer sale payments). Replaced by the licence server (S3a). |
| `platform_audit_logs` | platform.py | Super Admin audit trail. |
| `return_handoffs` | platform.py | Super Admin 'return' login tokens. |
| `sales_executives` | platform.py | Sales Executive portal (D6). |
| `super_admins` | platform.py | Super Admin portal (D6). |
| `support_handoffs` | platform.py | Super Admin 'login as client' tokens. |
| `storefront_assets` | storefront.py | Public storefront images (D6). |
| `storefront_configs` | storefront.py | Public storefront (D6). |
| `storefront_domains` | storefront.py | Custom domains (D6). |
| `storefront_offers` | storefront.py | Storefront offers (D6). |
| `storefront_order_events` | storefront.py | Order status history (D6). |
| `storefront_order_items` | storefront.py | Order lines (D6). |
| `storefront_orders` | storefront.py | Online orders; links to sales.sale_id when accepted. Not part of the desktop product (D6). |
| `storefront_products` | storefront.py | Which products are listed online (D6). |
| `website_packages` | website.py | Custom Website Manager (D6). |
| `website_versions` | website.py | Custom Website Manager (D6). |
| `website_build_env` | website_publish.py | Custom Website Manager (D6). |
| `website_builds` | website_publish.py | Custom Website Manager build queue (D6). |
| `website_files` | website_publish.py | Custom Website Manager (D6). |
| `website_publications` | website_publish.py | Custom Website Manager (D6). |
| `website_publish_events` | website_publish.py | Custom Website Manager (D6). |
| `whatsapp_connections` | whatsapp.py | Holds an encrypted Meta access token; must not live on customer PCs (R7). Not in desktop modes (inbound bot needs a public webhook; decision deferred to the S3d ADR). |
| `whatsapp_messages` | whatsapp.py | Webhook message log. As above. |

## 4. Columns that are NEVER in a sync payload (derived caches)

| Column | Rebuilt from |
|---|---|
| `products.stock_qty` | sum of `inventory_movements` for the product |
| `branch_stock.qty` (whole table) | sum of movements per (product, branch) |
| `product_batches.qty_remaining` | sum of movements per batch |
| `products.latest_batch_no`, `products.latest_expiry_date` | newest batch of the product |
| `sales.amount_paid`, `sales.status`, `sales.profit` | `sale_payments`, `sale_items` |
| `purchase_bills.amount_paid`, `purchase_bills.status` | `purchase_payments` |
| `product_categories.image_asset_id`, `.show_on_website` | storefront only, excluded |

## 5. Tables added by S5a (migration 0025, 16-18 Nov 2026): they EXIST now; nothing writes sync events yet

| New table | Category | Purpose |
|---|---|---|
| `inventory_movements` | synced-ledger (derived per device in S5a: written in the same transaction as every stock change, desktop modes only) | Append-only stock ledger (movement_uuid, product, batch, branch, qty_delta, reason, source document uuid, device_id, UTC time). Does not exist today: `stock_movement.py` is only a report. |
| `device_info` | local-only | This device's id, device code, tenant id. |
| `sync_outbox` | local-only | Events waiting to be pushed (written in the same transaction as the business rows). |
| `sync_inbox` | local-only | Applied events, unique on event_uuid (idempotent apply). |
| `sync_conflicts` | local-only (reported to cloud) | Conflict records with who/what/when/resolution. |
| `sync_log`, `sync_state` | local-only | One row per sync cycle; cursor of the last acknowledged event. |
| `tombstones` | synced-master | Deletes of master rows (branches/customers/etc. are deactivated, not deleted, where the app already does that). |

Also added by S5a: `sync_uuid` on every synced-ledger and synced-master table; `device_id` on transactional rows; `updated_at`/`row_version` where missing (known gaps: `products`, `suppliers`, `doctors`, `manufacturers`, `customers`, `product_batches` have no `updated_at` today).

## 6. Merge rules still to be approved (S5d)

1. Duplicate product / customer / supplier created offline on two devices: flagged automatically, merged only by an explicit owner action. Proposed key order: barcode, then lower(name)+pack_size.
2. Same field changed on two devices: later UTC timestamp wins, tie -> lower device code, always recorded in `sync_conflicts`.
3. Negative stock after merging: the sales stay, a conflict is shown, the owner posts an adjustment (never silently clamped).
4. Device clock more than the allowed skew away from server time: the event is accepted but flagged (limit to be set in S5d).

## 7. Open questions that affect this table (also in section 9 of ARCHITECTURE.md and in OPEN_ISSUES.md)

- **Q7** Must staff logins be identical on every PC in Cloud Sync mode? (Default here: no, `tenant_users`, `roles`, `role_permissions`, `user_branches` are local-only.)
- **Q8** Should the owner see every device's audit trail in one place? (Default: no, `tenant_audit_logs` is local-only.)
- **Q9** Should the customer email opt-out (`customer_contacts`) be synced? (Default here: yes, sticky opt-out.)

**S5a as built:** all of the above exist (`app/models/sync.py`, `alembic/versions/0025_sync_preparation.py`). `sync_uuid` (NOT NULL, unique per shop) is on the 9 ledger and 9 master tables (`shop_settings` is keyed by name and has none); `device_id` (nullable, NULL until the device is registered in S5c) on the 9 ledger tables; `updated_at` (8 master tables) and `row_version` (all 9 master tables, bumped for a changed row in desktop modes). `inventory_movements` keeps product / batch / branch ids WITHOUT foreign keys so history survives a deleted master row; `tombstones` carries the delete. Writing: DECISIONS D4 addendum (S5a).

