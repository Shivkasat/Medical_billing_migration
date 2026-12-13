CREATE TABLE request_denials (
    id INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    action TEXT NOT NULL,
    error_code TEXT NOT NULL
);
CREATE INDEX denial_time ON request_denials (occurred_at);
