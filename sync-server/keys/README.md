Public key files only (purpose `licence` for device tokens, `sync-ops` for the ops API). Never put a private key, seed or .pem here (a test fails if you do).
In production the files are mounted from your deployment; the licence server's `keys/license_public_keys.json` is the file for `SYNC_DEVICE_KEYS_FILE`.
