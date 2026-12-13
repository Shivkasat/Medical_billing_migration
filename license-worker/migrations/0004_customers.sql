CREATE TABLE customers (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    email TEXT,
    phone TEXT,
    notes TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE tenants (
    id TEXT PRIMARY KEY NOT NULL,
    customer_id TEXT NOT NULL REFERENCES customers (id),
    store_id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX tenants_customer ON tenants (customer_id);
ALTER TABLE licenses ADD COLUMN tenant_record_id TEXT REFERENCES tenants (id);
ALTER TABLE licenses ADD COLUMN key_hint TEXT;
ALTER TABLE licenses ADD COLUMN revoked_reason TEXT;
