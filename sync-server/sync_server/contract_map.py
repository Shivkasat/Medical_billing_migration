"""How every column of the S5a tables (backend/app/models/sync.py) maps to the v1 contract. DATA ONLY: nothing is imported from backend/.
tests/test_contract_vs_s5a.py parses sync.py (text, no import) and fails when S5a gains or loses a column that is not listed here, so the contract cannot drift silently.

value: "<envelope or payload field>"  = travels as that field
       "local"                         = stays on the device, never sent
       "dropped: <why>"                = deliberately not sent
       "TRANSLATE: <how>"              = travels, but the value must be converted first (S5c)
"""
OUTBOX = {   # table sync_outbox -> push envelope
    "id": "local", "client_id": "dropped: the tenant comes only from the token", "event_uuid": "event_uuid", "device_id": "device_id",
    "event_type": "event_type", "entity_type": "entity_type", "entity_uuid": "entity_uuid",
    "payload": "TRANSLATE: Text column holding JSON -> JSON object `payload`",
    "created_at": "occurred_at", "pushed_at": "local", "attempts": "local", "last_error": "local",
}
INBOX = {    # table sync_inbox <- pull event
    "id": "local", "client_id": "local", "event_uuid": "event_uuid", "source_device_id": "device_id", "event_type": "event_type", "payload": "payload",
    "received_at": "local", "applied_at": "local", "status": "local", "error": "local",
}
MOVEMENT = {  # table inventory_movements -> payload.movements[]
    "id": "local", "movement_uuid": "movements[].movement_uuid", "client_id": "dropped: the tenant comes only from the token",
    "product_id": "TRANSLATE: integer id -> products.sync_uuid, sent as movements[].product_uuid",
    "batch_id": "TRANSLATE: integer id -> product_batches.sync_uuid, sent as movements[].batch_uuid (null = untracked stock)",
    "branch_id": "TRANSLATE: integer id -> branches.sync_uuid, sent as movements[].branch_uuid",
    "qty_delta": "movements[].qty_delta", "reason": "movements[].reason", "source_type": "movements[].source_type", "source_uuid": "movements[].source_uuid",
    "device_id": "device_id (envelope; one device per event)", "created_at": "dropped: the event's occurred_at is the time", "note": "dropped: free text, local",
}
CONFLICT = {  # table sync_conflicts -> POST /v1/conflicts
    "id": "local", "client_id": "dropped: the tenant comes only from the token", "entity_type": "entity_type", "entity_uuid": "entity_uuid", "field": "field",
    "local_value": "local_value", "remote_value": "remote_value", "detected_at": "detected_at", "resolved_at": "resolved_at", "resolution": "resolution",
}
S5A = {"SyncOutbox": OUTBOX, "SyncInbox": INBOX, "InventoryMovement": MOVEMENT, "SyncConflict": CONFLICT}

# What the contract needs and S5a's tables do not have. Each is solvable in S5c without touching the server.
MISMATCHES = [
    ("M1", "inventory_movements", "product_id / batch_id / branch_id are INTEGER ids of this device (no sync_uuid), but integer ids differ per device. The contract carries product_uuid / batch_uuid / branch_uuid. "
                                  "S5c must translate at event-build time; a movement whose master row was deleted has no uuid to look up (read it from the tombstone) - decide in S5c."),
    ("M2", "sync_outbox", "No schema_version column. The contract needs `schema_version` in every event. S5c puts it in the payload JSON (`v`) when it writes the outbox row and copies it up when pushing, or adds a column in migration 0026."),
    ("M3", "sync_outbox", "device_id is nullable and stays NULL until the device registers. The server refuses an event whose device_id is not the registered id (device_mismatch). S5c must register first and back-fill device_id on every pending row."),
    ("M4", "sync_outbox", "payload is TEXT with JSON inside; the contract sends a JSON object. Parse on push (and keep the text canonical so a resend hashes the same - the server hashes a canonical form, so spelling differences are harmless)."),
    ("M5", "sync_inbox", "No server sequence number. The pull cursor is `seq`; S5c keeps it in sync_state (key e.g. pull_cursor) and advances it only after the page is applied. A column `server_seq` is recommended for diagnostics, not required."),
    ("M6", "sync_inbox", "No entity_type / entity_uuid / occurred_at / device_code columns; they are in the pulled event and can live in the payload JSON the inbox already stores (store the whole pulled event as `payload`)."),
    ("M7", "sync_conflicts", "No stable identity: only an integer id. The upload is idempotent by `conflict_uuid`. Use uuid5(namespace, '<device_id>:<local id>') (deterministic, no migration) or add a column; also no event_uuid link (optional field)."),
    ("M8", "DATA_CATEGORIES.md", "Says device_info holds the tenant id; the model has no such column (only device_id, device_code, label). The tenant id lives in the licence / clients.client_code; nothing needed by the contract."),
    ("M9", "DATA_CATEGORIES.md / D9", "shop_settings is listed as synced-master (10 master tables) but has no sync_uuid (keyed by name): it travels as event `shop_setting.changed` with the key as entity_uuid-less identity in the payload."),
    ("M10", "DECISIONS.md", "The step prompt asks to record the decisions as D11, but D11 (cloud gateway) and D12 (inbound WhatsApp ADR) already exist. Recorded as D13."),
    ("M11", "D5 / sync_server", "The device code (A, B, ...) is assigned at registration by the server and returned; device_info.device_code is String(8), the server issues at most 8 characters (A..ZZZZZZZZ)."),
]
