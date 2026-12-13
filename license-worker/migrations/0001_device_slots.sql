CREATE TABLE licenses (
    id TEXT PRIMARY KEY NOT NULL,
    device_limit INTEGER NOT NULL CHECK (device_limit > 0)
);

CREATE TABLE devices (
    id TEXT PRIMARY KEY NOT NULL,
    license_id TEXT NOT NULL REFERENCES licenses (id),
    fingerprint TEXT NOT NULL,
    deactivated_at TEXT
);

CREATE UNIQUE INDEX active_device_fingerprint
    ON devices (license_id, fingerprint)
    WHERE deactivated_at IS NULL;

-- Keep the capacity check in the write statement's transaction. Separate
-- count and insert calls from two Worker invocations can race.
CREATE TRIGGER enforce_device_limit
BEFORE INSERT ON devices
WHEN NEW.deactivated_at IS NULL
BEGIN
    SELECT RAISE(ABORT, 'device_limit')
    WHERE (SELECT COUNT(*) FROM devices
           WHERE license_id = NEW.license_id AND deactivated_at IS NULL)
       >= (SELECT device_limit FROM licenses WHERE id = NEW.license_id);
END;
