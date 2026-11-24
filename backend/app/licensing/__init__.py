"""Desktop licence client (local-first step S3b). Used in desktop modes ONLY; cloud never imports it (see core/deps.py guard).

    keys.py          embedded public keys (+ dev-only override)
    verify.py        COPY of license-server/license_server/verify.py (byte-identical, a test checks it)
    fingerprint.py   device fingerprint hash (64 hex)
    store.py         licence file in <ProgramData>\\Medverse\\license (atomic, MAC protected)
    rules.py         pure state rules: grace, expiry, clock rollback, verdicts
    transport.py     HTTPS client (stdlib), network problems are never verdicts
    manager.py       activate / refresh / deactivate / status + background refresher
    localshop.py     tenant mapping and first-install shop creation (database side)
    gate.py          the read-only gate used by core/deps.py
    router.py        /api/license/* endpoints
"""
