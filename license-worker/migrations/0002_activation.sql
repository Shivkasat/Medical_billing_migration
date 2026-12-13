ALTER TABLE licenses ADD COLUMN key_hash TEXT;
ALTER TABLE licenses ADD COLUMN tenant_id TEXT;
ALTER TABLE licenses ADD COLUMN plan TEXT;
ALTER TABLE licenses ADD COLUMN term TEXT;
ALTER TABLE licenses ADD COLUMN starts_at TEXT;
ALTER TABLE licenses ADD COLUMN expires_at TEXT;
ALTER TABLE licenses ADD COLUMN revoked_at TEXT;
ALTER TABLE licenses ADD COLUMN offline_grace_days INTEGER;
ALTER TABLE licenses ADD COLUMN limits_json TEXT NOT NULL DEFAULT '{}';
CREATE UNIQUE INDEX license_key_hash ON licenses (key_hash);

ALTER TABLE devices ADD COLUMN secret_hash TEXT;
ALTER TABLE devices ADD COLUMN name TEXT;
ALTER TABLE devices ADD COLUMN app_version TEXT;
ALTER TABLE devices ADD COLUMN last_seen_at TEXT;

CREATE TABLE request_nonces (
    hash TEXT PRIMARY KEY NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX request_nonce_time ON request_nonces (created_at);

CREATE TABLE device_audit (
    id INTEGER PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES devices (id),
    action TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);

CREATE TRIGGER enforce_reactivation_limit
BEFORE UPDATE OF deactivated_at ON devices
WHEN OLD.deactivated_at IS NOT NULL AND NEW.deactivated_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'device_limit')
    WHERE (SELECT COUNT(*) FROM devices
           WHERE license_id = NEW.license_id AND deactivated_at IS NULL)
       >= (SELECT device_limit FROM licenses WHERE id = NEW.license_id);
END;
