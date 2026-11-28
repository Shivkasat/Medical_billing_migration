from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from sync_server import migrate
from sync_server.models import Base


def test_upgrade_and_downgrade_on_sqlite(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    migrate.upgrade(url)
    eng = create_engine(url)
    assert set(inspect(eng).get_table_names()) >= {"tenants", "devices", "sync_policy", "events", "conflicts", "audit_log", "alembic_version"}
    with eng.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    eng.dispose()
    migrate.downgrade(url, "base")
    assert set(inspect(create_engine(url)).get_table_names()) == {"alembic_version"}


@pytest.mark.pg
def test_real_postgres_no_drift_downgrade_upgrade_and_append_only_audit(pg_cluster):
    name = "mig_check"
    pg_cluster.admin(f"CREATE DATABASE {name}")
    url = pg_cluster.url(name)
    migrate.upgrade(url)
    eng = create_engine(url)
    with eng.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []                      # models and migration agree on real PostgreSQL
    with eng.begin() as c:
        c.execute(text("INSERT INTO audit_log (at, actor, action) VALUES (now(), 'x', 'y')"))
    for stmt in ("UPDATE audit_log SET action='z'", "DELETE FROM audit_log"):
        with pytest.raises(Exception, match="append-only"):
            with eng.begin() as c:
                c.execute(text(stmt))
    eng.dispose()
    migrate.downgrade(url, "base")
    migrate.upgrade(url)
    assert migrate.current_head() == "0003"      # S5d added 0002 (devices.events_pushed), S5e added 0003 (tenant_pairing)
