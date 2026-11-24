"""Needs real PostgreSQL (skipped on the SQLite run): migrations, the append-only audit trigger, concurrency on the device limit."""
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from license_server import migrate
from license_server.main import create_app

from .conftest import PG_URL, activate, fp, make_settings, nonce

pytestmark = pytest.mark.pg


def test_migrations_match_the_models_exactly(engine):
    """`alembic check` equivalent: autogenerate finds no difference between the migrated schema and the models."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from license_server.models import Base
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == []


def test_alembic_version_is_head(engine):
    with engine.connect() as c:
        assert c.execute(text("select version_num from alembic_version")).scalar_one() == migrate.current_head() == "0002"


def test_downgrade_and_upgrade_roundtrip():
    from sqlalchemy import create_engine
    scratch = PG_URL.rsplit("/", 1)[0] + "/licdb_roundtrip"
    admin_engine = create_engine(PG_URL, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS licdb_roundtrip"))
        c.execute(text("CREATE DATABASE licdb_roundtrip"))
    try:
        migrate.upgrade(scratch)
        migrate.downgrade(scratch, "base")
        eng = create_engine(scratch)
        with eng.connect() as c:
            assert c.execute(text("select count(*) from information_schema.tables where table_schema='public' and table_name <> 'alembic_version'")).scalar_one() == 0
            assert c.execute(text("select count(*) from pg_proc where proname='audit_log_append_only'")).scalar_one() == 0
        eng.dispose()
        migrate.upgrade(scratch)
    finally:
        with admin_engine.connect() as c:
            c.execute(text("DROP DATABASE IF EXISTS licdb_roundtrip WITH (FORCE)"))
        admin_engine.dispose()


def test_audit_log_refuses_update_delete_and_truncate(engine):
    with engine.begin() as c:
        c.execute(text("insert into audit_log(at, actor_type, action) values (now(), 'system', 'probe')"))
    for sql in ("update audit_log set action='tampered'", "delete from audit_log", "truncate audit_log"):
        with pytest.raises(DBAPIError, match="append-only"):
            with engine.begin() as c:
                c.execute(text(sql))
    with engine.connect() as c:
        assert c.execute(text("select action from audit_log")).scalar_one() == "probe"


def test_database_constraints(engine, admin):
    lic = admin.new_licence()
    for sql in ("update licences set device_limit = 0", "update licences set term = 'weekly'", "update licences set status = 'paused'",
                "update licences set offline_grace_days = 30", "update licences set expires_at = starts_at - interval '1 day'"):
        with pytest.raises(DBAPIError):
            with engine.begin() as c:
                c.execute(text(sql))


def test_concurrent_activations_cannot_beat_the_device_limit(tmp_path, signer, clock, engine, app, admin):
    lic = admin.new_licence(plan="standard")                  # device_limit 2
    results = []

    def worker(i):
        with TestClient(app) as c:
            results.append(activate(c, lic["key"], f"racer-{i}").status_code)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert sorted(results) == [200, 200] + [409] * 6
    with engine.connect() as c:
        assert c.execute(text("select count(*) from devices where status='active'")).scalar_one() == 2


def test_concurrent_identical_nonce_only_one_wins(app, admin):
    lic = admin.new_licence(plan="pro")
    n = nonce()
    results = []

    def worker(i):
        with TestClient(app) as c:
            results.append(activate(c, lic["key"], f"same-nonce-{i}", n=n).status_code)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert sorted(results) == [200] + [409] * 5


def test_concurrent_same_device_activation_makes_one_device_row(app, admin, engine):
    lic = admin.new_licence(plan="pro")
    results = []

    def worker(_):
        with TestClient(app) as c:
            results.append(activate(c, lic["key"], "one-pc").status_code)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert results.count(200) == 6
    with engine.connect() as c:
        assert c.execute(text("select count(*) from devices")).scalar_one() == 1
