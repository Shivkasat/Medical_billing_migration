"""S4c: concurrency and failure drills for the LAN Server against a REAL PostgreSQL 16 and the real service (`python -m app.desktop.medverse_service run`
in lan_server mode, real HTTPS with the store CA). Needs MEDVERSE_TEST_PG_BIN (PostgreSQL 16 bin folder) and a non-root user.

    MEDVERSE_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m scripts.lan_load --out lan_load_results.json
"""
import os as _os

# The driver itself imports app code only to seed rows into the REAL PostgreSQL with explicit engines; these keep app.config quiet.
# The service process under test gets its own environment (harness.Install.env) with both removed.
_os.environ.setdefault("SECRET_KEY", "lan-load-driver-not-a-secret")
_os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
_os.environ.setdefault("MEDVERSE_LEDGER", "1")      # S5a: rows seeded by the driver get their opening movements too
