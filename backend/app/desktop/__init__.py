"""Desktop-install helpers (local-first, S2b onward): embedded PostgreSQL lifecycle, migrations, backups, ACLs.

Nothing in this package is imported by the cloud SaaS. Nothing here imports app.config at import time (config.py may
import app.desktop.pg_manager to find the managed database; the other way round would be a circular import).
"""
