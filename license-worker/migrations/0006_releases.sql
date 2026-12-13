CREATE TABLE releases (
    id TEXT PRIMARY KEY NOT NULL,
    version TEXT NOT NULL,
    channel TEXT NOT NULL,
    manifest TEXT NOT NULL,
    registered_by TEXT NOT NULL REFERENCES admin_users (id),
    UNIQUE (version, channel)
);
