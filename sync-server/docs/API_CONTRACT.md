# Sync server API contract v1 (for S5c)

Base: `https://<sync-host>/v1`. JSON in, JSON out, UTF-8. Version of this contract: **1** (event `schema_version` 1). Adding fields, event types or error codes is backward compatible; the desktop must ignore what it does not know.

## 1. Authentication and the tenant

Every device call carries `Authorization: Bearer <device access token>`.

* Ed25519 (`alg EdDSA`), header `typ` = `medverse-sync/1`, signed over the domain prefix `medverse-sync-v1\0` + `header_b64.payload_b64`. A **licence token** (`medverse-licence/1`, prefix `medverse-licence-v1\0`) is never accepted here and a sync token is never accepted by the licence verifier, even with the same key pair (tested in both directions against the real `license_server/verify.py`).
* Claims (all required): `scope="sync"`, `tenant_id` (store id = `clients.client_code`, 1..20 of `A-Z a-z 0-9 _ -`), `device_id` (the **licence** device id, uuid), `licence_id`, `licence_expires_at`, `issued_at`, `expires_at` (`YYYY-MM-DDTHH:MM:SSZ`). The server refuses a token whose lifetime is over 24 h (the licence server issues ~1 h), an expired token (`token_expired`) and a token whose licence has ended (`licence_expired`).
* **The tenant is taken only from the verified token.** A `tenant_id` in the body, the query string or any header is ignored (never read, never stored, never an error).
* Revocation (decision A): the licence server pushes device/store status to the ops API (section 7); the sync server also keeps its own `devices` table. A revoked device gets `403 device_revoked` on every endpoint at once; a device that was not told about yet is stopped at the latest when its short-lived token expires.
* A device must be registered (section 2) before anything else; until then `403 device_not_registered`.

Errors always: `{"error": {"code": "...", "message": "...", "details": {}}}`. Validation errors never echo the input.

| HTTP | code | meaning / what the agent does |
|---|---|---|
| 401 | `auth_required` | no Bearer token |
| 401 | `token_invalid` (`details.reason`) | malformed, wrong key, wrong domain/typ, bad claims, lifetime too long |
| 401 | `token_expired` | refresh the token at the licence server, retry |
| 403 | `licence_expired` | stop syncing, tell the user |
| 403 | `tenant_suspended`, `device_revoked`, `device_not_registered` | stop; (register first) |
| 409 | `device_conflict`, `device_id_taken` | registration refused (reinstall / duplicate id): owner action |
| 409 | `cursor_ahead` (`details.last_seq`) | the server's log is shorter than your cursor (restored server): ask the owner, then restart from 0 |
| 413 | `batch_too_large` | batch over the count or byte limit; nothing was processed; split it |
| 422 | `invalid_request` | body shape; `details.fields` |
| 503 | `busy` | lock/statement timeout; retry with back-off (a push is idempotent) |
| 500 | `internal_error` | retry with back-off; nothing from the failed request was stored |

## 2. Devices

`POST /devices/register` body `{"device_id": "<device_info.device_id>", "label": "...", "app_version": "..."}` -> 200
`{"device_id", "device_code", "tenant_id", "last_seq", "policy_version", "policy": {<group>: bool}, "limits": {...}}`.
`device_code` (`A`, `B`, ... `Z`, `AA`, ...; unique per store, never reused) is the `<DEV>` of D5 numbers. Idempotent for the same licence device + same `device_id`. A reinstall with a new `device_id` is `409 device_conflict`, not silently re-bound.
`POST /devices/heartbeat` body `{"app_version", "pending_events", "last_cursor"}` (all optional) -> `{"status":"ok","server_time","device_code","last_seq","policy_version","limits"}`. When `policy_version` changed, call `GET /policy`.
`GET /policy` -> `{"policy_version", "entities": {"sales": {"enabled", "category", "tables"}, ...}}`: the agent should not even write events of a disabled group.

## 3. Push (decision B: per event, one transaction per batch)

`POST /events/push` body `{"events": [Event, ...]}`, 1..500 events, <= 5 MB. Response 200 (even when some events are rejected):

```json
{"results": [{"event_uuid": "...", "status": "accepted", "seq": 41},
             {"event_uuid": "...", "status": "duplicate"},
             {"event_uuid": "...", "status": "rejected", "code": "category_disabled", "message": "...", "details": {"entity_group": "expenses"}}],
 "accepted": 1, "duplicates": 1, "rejected": 1, "last_seq": 41}
```

`results` has one entry per request event, **in request order**. The agent marks `accepted` and `duplicate` as pushed (`pushed_at`); for `rejected` it records `code` in `last_error` (`attempts`++). A rejected event never costs a sequence number and never stops the others. After a lost response or a crash: **send the same events again** (duplicates are acknowledged, new ones accepted; nothing is lost or doubled).

### Event (push envelope = `sync_outbox` row)

| field | type | from `sync_outbox` | rules |
|---|---|---|---|
| `event_uuid` | uuid | `event_uuid` | idempotency key per store |
| `device_id` | uuid | `device_id` | must equal the `device_id` registered for the calling device, else `device_mismatch` |
| `event_type` | string <= 60 | `event_type` | must be in the catalogue (section 5) |
| `entity_type` | string <= 40 or null | `entity_type` | |
| `entity_uuid` | uuid or null | `entity_uuid` | `sync_uuid` of the main row |
| `schema_version` | int | (not in S5a, M2) | `1` |
| `occurred_at` | ISO 8601 with offset, use `...Z` | `created_at` | the device clock (kept as data; skew rules are S5d) |
| `payload` | JSON object | `payload` (TEXT -> parse) | <= 256 KB (canonical JSON), depth <= 24 |

Payload rules the server enforces: **foreign keys inside payloads are sync uuids**; derived caches never travel and an event containing any of these keys anywhere is rejected `counter_value_forbidden`: `stock_qty`, `qty_remaining`, `latest_batch_no`, `latest_expiry_date`, `branch_stock`, `branch_qty`, `amount_paid`, `profit` (DATA_CATEGORIES section 4). Receivers also ignore `status` of sales / bills and recompute it.

### Stock = ledger movements only (D4)

An event that changes stock carries `payload.movements`, a list (<= 2000) of

```json
{"movement_uuid": "uuid", "product_uuid": "uuid", "batch_uuid": "uuid|null", "branch_uuid": "uuid|null",
 "qty_delta": -2, "reason": "sale|purchase|refund|purchase_return|adjustment|transfer|opening", "source_type": "sale", "source_uuid": "uuid|null"}
```

one entry per `inventory_movements` row (`qty_delta` non-zero integer, no booleans, no strings). Integer ids (`product_id`, `batch_id`, `branch_id`, `id`, `client_id`) inside a movement are rejected `integer_id_forbidden`; a malformed movement is `invalid_movements`. `stock.adjusted` (opening balance, manual adjustment with no document) must carry at least one movement. A stock transfer is one `stock_transfer.created` event with two movements. The receiver applies the movements idempotently by `movement_uuid` and recomputes the three counters.

### Rejection codes (per event)

`invalid_event`, `device_mismatch`, `unknown_event_type`, `not_syncable` (event of a local-only / cloud-only table), `unsupported_schema_version`, `event_too_large`, `payload_too_deep`, `counter_value_forbidden`, `invalid_movements`, `integer_id_forbidden`, `category_disabled`, **`event_uuid_reused`** (the same `event_uuid` was accepted before with different content: an ERROR, never a silent skip; content = event_type, entity_type, entity_uuid, device_id, occurred_at, schema_version and payload, compared canonically, so key order and spacing do not matter).
Duplicate detection is per store: another store's event ids are invisible.

## 4. Pull

`GET /events/pull?after=<cursor>&limit=<n>&include_own=false` -> `{"events": [PulledEvent], "next_cursor": int, "has_more": bool, "last_seq": int}`.

* `seq` is the store's server-assigned sequence (1, 2, 3 ...), issued in **commit order** with no gaps: the store row is locked until the push commits, and a failed push issues nothing. A reader that has seen `seq` N has seen every seq <= N, so `after=cursor` can never skip an event, also while other devices push (tested on real PostgreSQL with two writers and a reader).
* Order is `seq` (arrival at the server), not `occurred_at`. Events may arrive before the events they refer to (a payment before its sale): the applier keeps them pending and retries.
* `limit` is clamped to the server maximum (default 500). `include_own=false` (default) leaves out the caller's own events; `next_cursor` still advances past them (a page that scanned only own events returns `events: []` and a larger cursor).
* Save `next_cursor` (in `sync_state`) **only after the page was applied**. Resume from it after any crash. `has_more=false` means "caught up to `last_seq`".
* `after` above the log's end is `409 cursor_ahead`.

PulledEvent = `{"seq", "event_uuid", "device_id", "device_code", "event_type", "entity_type", "entity_uuid", "schema_version", "occurred_at", "received_at", "payload"}`.

## 5. Event catalogue v1 and policy groups (D9)

The category is derived from the event type; a device cannot claim one. Policy switches work per entity group (default: every group below is ON).

| group | category | event types | carries tables |
|---|---|---|---|
| sales | synced-ledger | `sale.created`, `sale.refunded`, `sale.payment_added`, `sale.corrected` | sales (REF- rows), sale_items, sale_payments |
| purchases | synced-ledger | `purchase.bill_created`, `purchase.line_created`, `purchase.payment_added`, `purchase.corrected` | purchase_bills, purchases, purchase_payments |
| purchase_returns | synced-ledger | `purchase_return.created` | purchase_returns |
| stock_transfers | synced-ledger | `stock_transfer.created` | stock_transfers |
| expenses | synced-ledger | `expense.created`, `expense.voided` | expenses |
| stock_adjustments | synced-ledger | `stock.adjusted` | movements that belong to no document |
| products, product_batches, product_categories, customers, customer_contacts, doctors, manufacturers, suppliers | synced-master | `<name>.upserted`, `<name>.deleted` (`product.`, `product_batch.`, `product_category.`, `customer.`, `customer_contact.`, `doctor.`, `manufacturer.`, `supplier.`) | the table of that name (batch: identity only) |
| branches | synced-master | `branch.upserted` (never deleted) | branches |
| shop_settings | synced-master | `shop_setting.changed` | shop_settings (3 keys) |

`sale.corrected` / `purchase.corrected` / `expense.voided` are the compensating events for edits and deletes (D4 consequences); their payloads are S5d's to define. Event types of local-only or cloud-only tables are `not_syncable`. Names in this table are the contract: S5c should use exactly these.

## 6. Conflict reports

`POST /conflicts` body `{"conflicts": [{"conflict_uuid", "event_uuid"?, "entity_type", "entity_uuid"?, "field"?, "local_value"?, "remote_value"?, "detected_at", "resolved_at"?, "resolution"?}]}` (1..200) -> `{"results": [{"conflict_uuid", "status": "accepted|updated|duplicate|rejected", ...}]}`. Idempotent by `conflict_uuid` inside the store; a later upload that adds `resolved_at`/`resolution` returns `updated`; a conflict reported by another device of the store is `rejected device_mismatch`. `GET /conflicts?limit=` lists the store's conflicts (newest first) for the owner screen (S5e). `sync_conflicts` has no uuid: see M7.

## 7. Operations API (licence server and owner; NOT the desktop)

Bearer = **ops token**: `typ medverse-sync-ops/1`, domain `medverse-sync-ops-v1\0`, claims `scope="ops"`, `sub`, `role` (`owner` | `licence-service`), <= 1 h. Keys: `SYNC_OPS_KEYS_FILE` (purpose `sync-ops`); without it the whole API answers `503 ops_disabled`. A device token never works here and an ops token never works on the device API. Here the tenant id is in the path because the caller is not a shop.

* `POST /ops/tenants/{tenant}/status` `{"status": "active|suspended"}` (both roles)
* `POST /ops/tenants/{tenant}/licence-devices/{licence_device_id}/status` `{"status": "active|revoked", "reason"}` (both roles; revoking a device that never registered pre-blocks it)
* `GET|PUT /ops/tenants/{tenant}/policy` (decision D: **owner role only**) `PUT {"categories": {"synced-master": false}, "entities": {"expenses": false}}` (categories first, then entities) -> effective policy. `policy_version` increases on every change.

## 8. Limits (decision C; environment variables)

Event 256 KB, batch 500 events and 5 MB (refused before parsing, also when streamed without Content-Length), pull page 500, 200 conflicts per request. They are returned by `register` and `heartbeat` so the agent adapts.

## 9. Health

`GET /healthz` -> `{"status":"ok","version"}` or 503. No authentication, no data.

## 10. Mismatches with S5a (`app/models/sync.py`)

Machine-checked by `tests/test_contract_vs_s5a.py` (every S5a column is mapped in `sync_server/contract_map.py`; a new column fails the test).

| id | where | mismatch and what S5c does |
|---|---|---|
| M1 | inventory_movements | product_id / batch_id / branch_id are INTEGER ids of this device (no sync_uuid), but integer ids differ per device. The contract carries product_uuid / batch_uuid / branch_uuid. S5c must translate at event-build time; a movement whose master row was deleted has no uuid to look up (read it from the tombstone) - decide in S5c. |
| M2 | sync_outbox | No schema_version column. The contract needs `schema_version` in every event. S5c puts it in the payload JSON (`v`) when it writes the outbox row and copies it up when pushing, or adds a column in migration 0026. |
| M3 | sync_outbox | device_id is nullable and stays NULL until the device registers. The server refuses an event whose device_id is not the registered id (device_mismatch). S5c must register first and back-fill device_id on every pending row. |
| M4 | sync_outbox | payload is TEXT with JSON inside; the contract sends a JSON object. Parse on push (and keep the text canonical so a resend hashes the same - the server hashes a canonical form, so spelling differences are harmless). |
| M5 | sync_inbox | No server sequence number. The pull cursor is `seq`; S5c keeps it in sync_state (key e.g. pull_cursor) and advances it only after the page is applied. A column `server_seq` is recommended for diagnostics, not required. |
| M6 | sync_inbox | No entity_type / entity_uuid / occurred_at / device_code columns; they are in the pulled event and can live in the payload JSON the inbox already stores (store the whole pulled event as `payload`). |
| M7 | sync_conflicts | No stable identity: only an integer id. The upload is idempotent by `conflict_uuid`. Use uuid5(namespace, '<device_id>:<local id>') (deterministic, no migration) or add a column; also no event_uuid link (optional field). |
| M8 | DATA_CATEGORIES.md | Says device_info holds the tenant id; the model has no such column (only device_id, device_code, label). The tenant id lives in the licence / clients.client_code; nothing needed by the contract. |
| M9 | DATA_CATEGORIES.md / D9 | shop_settings is listed as synced-master (10 master tables) but has no sync_uuid (keyed by name): it travels as event `shop_setting.changed` with the key as entity_uuid-less identity in the payload. |
| M10 | DECISIONS.md | The step prompt asks to record the decisions as D11, but D11 (cloud gateway) and D12 (inbound WhatsApp ADR) already exist. Recorded as D13. |
| M11 | D5 / sync_server | The device code (A, B, ...) is assigned at registration by the server and returned; device_info.device_code is String(8), the server issues at most 8 characters (A..ZZZZZZZZ). |

## 11. S5d additions (additive; no existing field changed)
* **Limits** (`limits` in register / heartbeat replies) gain `schema_versions: [1, 2]` and `rate: {device_events_per_minute, tenant_events_per_minute}`. Defaults 6,000 / 20,000 (0 = unlimited); env `SYNC_RATE_DEVICE_PER_MIN`, `SYNC_RATE_TENANT_PER_MIN`.
* **`POST /v1/events/push`** may answer `429 rate_limited` (`error.details = {retry_after, scope: "device" | "tenant"}`, header `Retry-After`). The whole batch is refused and nothing is stored; the device keeps its outbox and retries after `retry_after`. A batch larger than the burst passes once the bucket is full.
* **Register and heartbeat** replies gain `own_events` (events of THIS device in the log; a device with a smaller outbox than this number has probably restored an old backup).
* **Owner-only ops endpoints** (ops token with role `owner`; a device token or any other role gets 401/403):
  * `GET /v1/ops/tenants/{tenant}/devices` -> `{devices: [{device_id, device_code, status, label, licence_device_id, events_pushed, last_seen_at}]}`
  * `POST /v1/ops/tenants/{tenant}/devices/{device_id}/rebind` body `{licence_device_id}` -> moves the identity (device id, code, history) to a new licence device after a computer was replaced. 404 unknown device, 409 when the new licence device is already another device, refused for a revoked device. Audited (`device_rebound`). Never creates an identity, never touches events.
  * `GET /v1/ops/tenants/{tenant}/archive-candidates?years=5` -> read-only report of events older than the retention window. **There is no DELETE / PUT / PATCH on events or archive anywhere** (tested).
* **Migration 0002** adds `devices.events_pushed` (BigInteger, default 0, backfilled from the log). Downgrade drops it. PostgreSQL 13+ and SQLite.
* `GET /v1/events/pull?include_own=true` is unchanged; recovery uses it.


## 12. S5e additions (additive; no existing field or route changed)

Migration `0003` (new table `tenant_pairing`, empty). Everything below is read-only except the pairing code.

**Optional server-checked pairing code (R18).** Off until the owner sets a code for the store. `PUT /ops/tenants/{t}/pairing` body `{"code": "..."}` (6 to 64 characters, no spaces; **owner role**) sets or replaces it, `DELETE` clears it, `GET` returns `{"required", "updated_at", "updated_by"}` (never the code). While a code is set, `POST /devices/register` of a **new** licence device must carry `"pairing_code": "..."` (new optional body field, ignored when no code is set). A device that is already registered is not asked again (the code gates adding a device, not daily sync). Only a salted scrypt hash is stored; the code is never logged or audited. Refusals: `403 pairing_required` (no code sent), `403 pairing_invalid` (wrong code), `429 pairing_locked` (10 wrong codes in 15 minutes for the store; `Retry-After` 900). Wrong codes are counted in the audit log (`pairing_failed`, without the code).

**Devices of the store.** `GET /devices` (device token) -> `{"tenant_id", "server_time", "last_seq", "tenant_status", "devices": [{"device_code", "label", "status", "app_version", "health", "last_seen_at", "seconds_since_seen", "last_push_at", "events_pushed", "pending_events", "last_pull_cursor", "lag_events", "first_seen_at", "revoked_at", "revoked_reason", "this_device"}], "summary": {"ok", "behind", "silent", "revoked"}}`. No licence ids. `health`: `revoked`; `silent` (not seen for 10 minutes; the heartbeat is every 60 s); `behind` (seen recently, `lag_events` > 0); else `ok`. `lag_events` = `last_seq` minus the device's last reported pull cursor (null before its first heartbeat).
`GET /ops/tenants/{t}/devices/status` (ops token, **owner role**) -> the same, plus `device_id` and `licence_device_id` per device (and no `this_device`): the feed for the admin dashboard.

**Integrity (device token; rate-limited like a push of 500 events per call; reads the store's events, writes nothing).**
`GET /integrity/summary` -> `{"tenant_id", "last_seq", "events", "events_by_device", "entities": {<entity_type>: {"count", "digest"}}, "ledger": {"movements", "qty_total", "movements_digest", "products": {"count", "digest"}}}`. `digest` = sha256 (hex) over the sorted lower-case uuids, one per line. Entity types: masters `branch manufacturer supplier product_category product product_batch customer customer_contact doctor` (exist unless their LAST event is `<master>.deleted`) and documents `sale purchase_bill purchase purchase_return stock_transfer expense` (never disappear from the log: a void keeps the row). Ledger = movements carried by `synced-ledger` events, de-duplicated by `movement_uuid`; the per-product digest covers the non-zero sums.
`GET /integrity/entities?entity_type=...&after=<uuid>&limit=<=5000` -> `{"entity_type", "uuids", "next_after"}`; `GET /integrity/ledger-products?after=<uuid>&limit=<=5000` -> `{"products": [{"product_uuid", "qty"}], "next_after"}`. A device reads the pages only for a digest that differs. `422 invalid_request` for an unknown `entity_type`.
Cost: one scan of the store's events per summary; it is an owner / maintenance action (R22 in SYNC_RISKS).
