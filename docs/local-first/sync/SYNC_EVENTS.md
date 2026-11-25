# Sync events: payloads written by the desktop agent (S5c)

The envelope, limits, cursor and error codes are in `sync-server/docs/API_CONTRACT.md` (S5b). This file defines what is INSIDE `payload` for each event type and how the
receiver applies it. Code: `backend/app/sync/{schema,capture,apply,snapshot,agent}.py`. Every payload carries `"v": 1` (schema_version, mismatch M2).

## Rows
A row is a JSON object with the real column names, `"sync_uuid"`, and:
* foreign keys to a synced table become `<name>_uuid` (`product_id` -> `product_uuid`, `branch_id` -> `branch_uuid`, `supplier_id` -> `supplier_uuid`), looked up at write time;
* never sent: the integer `id`, `client_id`, `created_by` and every user id (users are local-only), `device_id`, foreign keys to non-synced tables (storefront assets),
  and the derived caches: `products.stock_qty / latest_batch_no / latest_expiry_date`, `product_batches.qty_remaining`, `sales.amount_paid / profit / status`,
  `purchase_bills.amount_paid / status`. The receiver recomputes them.
* Decimal -> string, date / datetime -> ISO 8601 (datetimes in UTC with `Z`).

## Movements (stock)
`payload.movements[]` = `{movement_uuid, product_uuid, batch_uuid|null, branch_uuid|null, qty_delta, reason, source_type, source_uuid}`, one per `inventory_movements` row of the
transaction; attached to the document event whose sync_uuid equals the movement's `source_uuid`; the rest travel as `stock.adjusted`. The receiver inserts them by
`movement_uuid` (idempotent) and then REWRITES the three counters of the touched products from the ledger sums (product, branch_stock, batch). A movement that cannot be
translated to uuids (its master row is gone without a tombstone) makes the event carry a null uuid: the server refuses it, the agent parks it and `sync_log` says so.
Billing never fails because of sync.

## Event types
| event | payload | receiver |
|---|---|---|
| `sale.created`, `sale.refunded` | `{sale: {row..., paid_at_sale}, items: [rows], payments: [rows], movements}` | insert once (idempotent by sale uuid); recompute profit, amount_paid, status |
| `sale.payment_added` | `{sale_uuid, payment: row, movements?}` | insert the payment (waits for the sale); recompute amount_paid / status |
| `sale.corrected` | same as created (full current state), or `{deleted: true, sync_uuid, movements}` | update fields, update / insert / delete children by uuid, apply the adjustment movements; or delete the sale with its children |
| `purchase.bill_created` / `purchase.corrected` | `{bill: row, lines: [rows], payments: [rows], movements}` / or `{deleted:true,...}` | same pattern; bill amount_paid = sum of payments, status by `status_for` |
| `purchase.payment_added` | `{bill_uuid, payment: row}` | insert the payment, recompute |
| `purchase.line_created`, `purchase.corrected` (bill-less) | `{line: row, movements}` | insert / update the line, apply movements |
| `purchase_return.created`, `stock_transfer.created` | `{row, movements}` | insert once; a transfer carries its two movements |
| `expense.created` | `{row}` (`edit: true` = upsert of an edited expense) | insert; with `edit` update by uuid |
| `expense.voided` | `{sync_uuid}` | delete |
| `stock.adjusted` | `{movements}` (the snapshot sends the whole ledger this way, `snapshot: true`) | movements only |
| `<master>.upserted` | `{row}` | create, or update by last writer (see below) |
| `<master>.deleted` | `{sync_uuid}` | delete (blocked by a reference = conflict `delete_blocked`) + tombstone |
`<master>` = product, product_batch, product_category, customer, customer_contact, doctor, manufacturer, supplier, branch (never deleted). `shop_setting.changed` is NOT written yet (see open items).

`paid_at_sale`: a bill paid in full by one mode has `amount_paid = grand_total` and NO payment rows (core/billing.sale_paid), a fact the rows cannot show later, so it is the one
non-derived flag sent. Receiver: `amount_paid` = sum of payment rows if there are rows, else grand_total when `paid_at_sale`, else 0; `status` paid / partial / due from that;
`profit` = `subtotal - sum(purchase_price*quantity) - discount` for a sale and `subtotal + cost - discount` for a refund (negative subtotal, routers/refunds.py).

## Merge rules in this step (D14 D)
* masters: last writer wins by `(updated_at, row_version)`; an older update that arrives later is not applied and recorded in `sync_conflicts` (`local_kept`, up to 5 fields).
  Note: `row_version` also grows when only the stock counters of a product change, so the tie-break by `updated_at` first matters; real field-level rules are S5d.
* a business key clash with another uuid (branch code, customer mobile, doctor registration no, manufacturer code, batch product+branch+batch no) is the SAME thing created on two
  devices: each device keeps its own uuid and stores the other as an ALIAS (`sync_state.alias`), so references from either side resolve; recorded as `identity_merged`.
  The provisioning-made default branch of every device is the usual case.
* a deleted master is never resurrected by a late upsert (tombstone check).
* ledger documents are never merged. Invoice number clash (D15.8): the device that issued a number NEVER changes it; the incoming copy is stored as `<no>~<first 4 hex of its device id>` (unique key only) and a conflict `duplicate_invoice_number` is recorded; `core.billing` numbering ignores the suffix. Known limit: on the other device that sale shows the marked number. Real fix: S5d (display number separate from identity).

## Agent behaviour
* outbox row written in the same transaction as the business rows (session hooks, like the ledger); written before registration too (device id = `device_info.device_id`);
* push: per-event results; `accepted`/`duplicate` set `pushed_at`; a rejected event is parked at once for permanent codes (`PERMANENT` in agent.py) or after 10 tries; parked events
  never block later ones and show in `/api/sync/status`;
* pull: page stored in `sync_inbox` (whole pulled event as payload, M6), applied, and `pull_cursor` saved in ONE transaction; events waiting for another row stay `received` and are
  retried in the same pass and on every later cycle; one failing event is marked `failed` and the rest go on;
* blocked states (stop, say why, do not restart on their own): `device_revoked`, `licence_expired`, `tenant_suspended`, `device_conflict`, `device_id_taken`, `cursor_ahead`,
  `licence_<verdict>` from the licence server;
* snapshot (D14 A): only the FIRST device of a store (server log empty) with data and an empty outbox publishes it (masters, documents, whole ledger as `stock.adjusted`, deterministic
  event ids, chunked with progress); a device that joins a store with events only pulls and logs `joined_with_local_data`.

## S5a mismatches (API_CONTRACT section 10) and what S5c did
M1 integer movement ids: translated at export; a deleted master's local id is kept in `tombstones.reason = "id:<n>"`. M2: `v` inside the payload. M3: events carry
`device_info.device_id` from the start; rows with NULL device_id are back-filled at registration. M4: parsed on push. M5: cursor in `sync_state.pull_cursor`. M6: the whole pulled
event is the inbox payload. M7: `conflict_uuid = uuid5(NS, "<device_id>:<local id>")`, no migration. M8/M9/M10/M11: unchanged (docs only).

## S5d additions (all backward compatible: a v1 reader ignores every new key)
* **Schema version 2** (master upserts and deletes only). Extra payload keys: `base_version` (the `row_version` the edit started from), `base` ({field: old value} of the changed fields, FK fields as `<x>_uuid`), `changed` (sorted field names). The server accepts versions listed in `limits.schema_versions` ([1, 2]); version 3 is refused (`unsupported_schema_version`, permanent). An agent whose server lists only 1 strips these keys and sends v1; an event of an unknown newer version received by a device waits (`wait_upgrade`) and is released after the app is upgraded.
* **`sale.created` / `sale.refunded`**: `sale.invoice_no` on the wire is the PRINTED number (`display_invoice_no`); the receiver derives its own unique key (clash marker if needed) and keeps the printed number as received.
* **`shop_setting.changed`** (entity_uuid = uuid5 of the setting key): `{"key", "value", "base"}`; applied last-writer by occurred_at, the loser is logged.
* **Snapshot events** (and the S5d sweep and merge publication) carry `"snapshot": true` in the payload: a repeated movement inside them is expected, not reported as a duplicate. Event ids are deterministic (`uuid5` of device, kind, key) so a repeat run produces the same ids.
* **Voids**: a delete of a ledger document is a `*.corrected` / `expense.voided` event; the receiver voids (never physically deletes).
* **Push result** adds `clock_skew_seconds` per event when `|occurred_at - received_at| > 24 h` (accepted, flagged).
* **Pull** `include_own=true` returns the device's own events too (used by owner recovery only).
