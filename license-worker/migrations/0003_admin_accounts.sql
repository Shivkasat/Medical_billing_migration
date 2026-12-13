CREATE TABLE admin_users (
    id TEXT PRIMARY KEY NOT NULL,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner', 'support', 'viewer')),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    mfa_secret_encrypted TEXT,
    last_totp_step INTEGER,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);

CREATE TABLE admin_sessions (
    token_hash TEXT PRIMARY KEY NOT NULL,
    user_id TEXT NOT NULL REFERENCES admin_users (id),
    expires_at TEXT NOT NULL,
    mfa_verified INTEGER NOT NULL CHECK (mfa_verified IN (0, 1))
);
CREATE INDEX admin_session_expiry ON admin_sessions (expires_at);

CREATE TABLE admin_audit (
    id INTEGER PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES admin_users (id),
    action TEXT NOT NULL,
    entity_id TEXT,
    occurred_at TEXT NOT NULL
);
