"""
S2b against a REAL PostgreSQL 16 (initdb, start, role/db, migrate, backup, restore, restart, kill -9, stale pid, port clash).

Skipped unless MEDVERSE_TEST_PG_BIN points at a PostgreSQL 16 'bin' folder. PostgreSQL refuses to run as root, so on Linux run
this as a normal user:

    MEDVERSE_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m pytest tests/test_desktop_pg_real.py -q -p no:cacheprovider

Everything lives in a scratch folder and a free port; the server is stopped at the end. Tests run in file order and share
one install on purpose (that is the point: a first start, then restarts, crashes and restores of the SAME data folder).
"""
from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import runtime
from app.desktop import migrate as mg
from app.desktop.backup import BackupError, BackupScheduler, BackupService
from app.desktop.pg_manager import PgPortInUseError, PgSettings, PostgresManager

PG_BIN = os.environ.get("MEDVERSE_TEST_PG_BIN", "").strip()
BACKEND = Path(__file__).resolve().parents[1]

pytestmark = [
    pytest.mark.skipif(not PG_BIN, reason="set MEDVERSE_TEST_PG_BIN to a PostgreSQL 16 bin folder to run the real-server tests"),
    pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="PostgreSQL refuses to run as root"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def mgr(tmp_path_factory):
    home = tmp_path_factory.mktemp("medverse_home")
    env = {"MEDVERSE_HOME": str(home), "MEDVERSE_PG_BIN": PG_BIN, "MEDVERSE_PG_PORT": str(_free_port())}
    m = PostgresManager(PgSettings.from_environment(env))
    m.test_env = env
    yield m
    try:
        m.stop(mode="immediate")
    except Exception:
        pass


@pytest.fixture(scope="module")
def backups(mgr):
    return BackupService(mgr)


def _pg_engine(mgr):
    return create_engine(mgr.database_url())


def _seed(mgr):
    from app.core.provisioning import create_client_with_owner, default_trial_expiry
    from app.models.business import Customer, Product, Supplier
    from app.models.platform import SubscriptionPlan
    from app.models.tenant import Permission

    eng = _pg_engine(mgr)
    with Session(eng) as db:
        Permission.seed_defaults(db)
        plan = SubscriptionPlan(name="Plan", price_monthly=100, max_users=10, max_products=500, max_bills_per_month=1000,
                                cloud_backup=True, advanced_reports=True, barcode_module=True, multi_user=True)
        db.add(plan)
        db.commit()
        c = create_client_with_owner(db, shop_name="Real PG Shop", owner_name="Owner", mobile="9990000000", email=None, address=None,
                                     gst_number=None, plan_id=plan.id, subscription_expiry=default_trial_expiry(), username="ownerx",
                                     password="correct-horse-battery", is_trial=True, created_by_type="super_admin", created_by_id=1)
        for i, n in enumerate(["paracetamol", "Aspirin", "amoxicillin", "Zinc"] * 5):
            db.add(Product(client_id=c.id, name=f"{n} {i}", selling_price=10 + i, purchase_price=7 + i, stock_qty=100))
        for i in range(4):
            db.add(Customer(client_id=c.id, name=f"Cust {i}", mobile=f"98000000{i:02d}"))
        db.add(Supplier(client_id=c.id, agency_name="Supplier 1"))
        db.commit()
    eng.dispose()


def _scalar(mgr, sql, db=None):
    conn = mgr.connect(db)
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            return cur.fetchone()[0]
    finally:
        conn.close()


# ── 1. first start ───────────────────────────────────────────────────────────────

def test_first_start_creates_cluster_role_and_database_on_loopback_only(mgr):
    r = mgr.ensure_running()
    assert (r.initialized_now, r.started_now, r.provisioned_now) == (True, True, True)
    assert _scalar(mgr, "SHOW listen_addresses") == "127.0.0.1" and int(_scalar(mgr, "SHOW port")) == mgr.s.port
    assert _scalar(mgr, "SELECT rolsuper FROM pg_roles WHERE rolname = current_user") is False        # the app role is not a superuser
    assert _scalar(mgr, "SELECT datlocprovider FROM pg_database WHERE datname = current_database()") in ("i", "c")
    assert mgr.list_databases() == ["medverse"]
    assert "***" in r.database_url_redacted and mgr.app_password() not in r.database_url_redacted


def test_the_server_does_not_answer_on_any_other_address(mgr):
    host = socket.gethostbyname(socket.gethostname())
    if host.startswith("127."):
        pytest.skip("this machine has no non-loopback address")
    with socket.socket() as s:
        s.settimeout(1)
        assert s.connect_ex((host, mgr.s.port)) != 0


def test_a_wrong_password_is_refused(mgr):
    import psycopg2

    with pytest.raises(psycopg2.OperationalError, match="password authentication failed"):
        psycopg2.connect(host="127.0.0.1", port=mgr.s.port, user="medverse", password="wrong", dbname="medverse", connect_timeout=3)


def test_second_ensure_running_changes_nothing_and_keeps_both_passwords(mgr):
    before = (mgr.s.admin_key_file.read_text(), mgr.s.app_key_file.read_text())
    r = mgr.ensure_running()
    assert (r.initialized_now, r.started_now, r.provisioned_now) == (False, False, False)
    assert (mgr.s.admin_key_file.read_text(), mgr.s.app_key_file.read_text()) == before


def test_no_password_appears_in_any_log_or_data_folder_setting(mgr):
    secrets_ = {mgr.s.admin_key_file.read_text().strip(), mgr.s.app_key_file.read_text().strip()}
    for f in list(mgr.s.paths.logs.rglob("*")) + [mgr.s.pgdata / "postgresql.conf", mgr.s.pgdata / "pg_hba.conf"]:
        if f.is_file():
            body = f.read_text(errors="replace")
            assert not any(s in body for s in secrets_), f
    if os.name != "nt":
        assert oct(mgr.s.admin_key_file.stat().st_mode & 0o777) == "0o600" and oct(mgr.s.app_key_file.stat().st_mode & 0o777) == "0o600"


# ── 2. migrate ───────────────────────────────────────────────────────────────────

def test_fresh_database_migrates_to_head_without_a_backup_and_has_no_drift(mgr, backups):
    res = mg.migrate_to_head(mgr, backups)
    assert res.migrated and res.fresh_database and res.backup is None and res.to_revision == res.head
    assert not list(mgr.s.paths.backups.glob("*.dump"))
    assert mg.migrate_to_head(mgr, backups).migrated is False
    command.check(mg.alembic_config(mgr.database_url()))          # models and migrations agree on real PostgreSQL
    _seed(mgr)


def test_a_database_behind_head_gets_a_verified_backup_then_upgrades(mgr, backups):
    cfg = mg.alembic_config(mgr.database_url())
    command.downgrade(cfg, "-1")
    assert mg.database_state(mgr.database_url())[1] != mg.head_revision(cfg)
    res = mg.migrate_to_head(mgr, backups)
    assert res.migrated and not res.fresh_database and res.backup is not None and res.backup.reason == "pre-migrate"
    assert res.backup.alembic_revision == res.from_revision and res.backup.row_counts["products"] == 20
    assert Path(res.backup.path).is_file() and backups.verify_backup(Path(res.backup.path)) == []
    assert mg.database_state(mgr.database_url())[1] == res.head


def test_a_failing_migration_rolls_back_keeps_the_backup_and_says_so(mgr, backups, tmp_path):
    scripts = tmp_path / "alembic"
    shutil.copytree(BACKEND / "alembic", scripts, ignore=shutil.ignore_patterns("__pycache__"))
    head = mg.head_revision(mg.alembic_config(mgr.database_url()))
    (scripts / "versions" / "9999_boom.py").write_text(textwrap.dedent(f'''
        from alembic import op
        revision = "9999"
        down_revision = "{head}"
        branch_labels = None
        depends_on = None
        def upgrade():
            op.execute("CREATE TABLE half_done_marker (id integer)")
            op.execute("SELECT 1/0")
        def downgrade():
            pass
    '''))
    with pytest.raises(mg.MigrationFailed) as e:
        mg.migrate_to_head(mgr, backups, script_location=scripts)
    err = e.value
    assert err.from_revision == head and err.now_revision == head and err.backup and Path(err.backup).is_file()
    assert "must not start" in str(err) and "division by zero" in str(err) and err.backup in str(err)
    assert _scalar(mgr, "SELECT to_regclass('public.half_done_marker')") is None          # the whole upgrade was rolled back
    assert _scalar(mgr, "SELECT count(*) FROM products") == 20                              # data untouched


def test_data_from_a_newer_version_is_refused_on_a_real_database(mgr, backups):
    eng = _pg_engine(mgr)
    with eng.begin() as c:
        c.execute(text("UPDATE alembic_version SET version_num = '9999_future'"))
    try:
        with pytest.raises(mg.DatabaseNewerThanProgram):
            mg.migrate_to_head(mgr, backups)
    finally:
        with eng.begin() as c:
            c.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": mg.head_revision(mg.alembic_config(mgr.database_url()))})
        eng.dispose()


# ── 3. backup / restore / integrity ──────────────────────────────────────────────────

def test_backup_manifest_matches_the_data_and_restore_into_a_fresh_database_matches_it(mgr, backups):
    info = backups.create_backup("manual")
    assert info.row_counts["products"] == 20 and info.row_counts["customers"] == 4 and info.row_counts["suppliers"] == 1
    assert info.alembic_revision == mg.head_revision(mg.alembic_config(mgr.database_url()))
    known = mg.revision_checker(mg.alembic_config(mgr.database_url()))
    res = backups.restore_to_new_database(Path(info.path), "medverse_restore_test", revision_ok=known)
    try:
        assert res.report.ok and res.report.row_counts == info.row_counts and res.report.schema_checked
        assert _scalar(mgr, "SELECT count(*) FROM products", "medverse_restore_test") == 20
        assert backups.check_integrity("medverse_restore_test", compare_schema_with="medverse").ok
    finally:
        mgr.drop_database("medverse_restore_test")
    assert mgr.list_databases() == ["medverse"]


def test_restore_drill_passes(mgr, backups):
    assert backups.restore_drill().report.ok and mgr.list_databases() == ["medverse"]


def test_a_tampered_backup_is_refused_before_any_database_is_created(mgr, backups):
    info = backups.create_backup("manual")
    data = bytearray(Path(info.path).read_bytes())
    data[len(data) // 2] ^= 0xFF
    Path(info.path).write_bytes(bytes(data))
    with pytest.raises(BackupError, match="checksum"):
        backups.restore_to_new_database(Path(info.path), "medverse_never_created")
    assert mgr.list_databases() == ["medverse"]
    Path(info.path).unlink()
    Path(info.path).with_suffix(".json").unlink()


def test_integrity_check_catches_missing_rows_and_schema_drift(mgr, backups):
    info = backups.create_backup("manual")
    res = backups.restore_to_new_database(Path(info.path), "medverse_damaged")
    try:
        eng = create_engine(mgr.database_url().rsplit("/", 1)[0] + "/medverse_damaged")
        with eng.begin() as c:
            c.execute(text("DELETE FROM products WHERE id IN (SELECT id FROM products LIMIT 3)"))
            c.execute(text("CREATE TABLE sneaky_extra (id integer)"))
        eng.dispose()
        report = backups.check_integrity("medverse_damaged", expected_counts=info.row_counts, compare_schema_with="medverse")
        assert not report.ok
        joined = " | ".join(report.problems)
        assert "products: 17 rows, expected 20" in joined
        report2 = backups.check_integrity("medverse_damaged", compare_schema_with="medverse")
        assert any("schema" in p for p in report2.problems)
    finally:
        mgr.drop_database("medverse_damaged")


def test_restore_to_live_swaps_data_and_keeps_the_old_data_and_a_safety_backup(mgr, backups):
    info = backups.create_backup("manual")
    conn = mgr.connect(autocommit=True)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM products WHERE id IN (SELECT id FROM products LIMIT 5)")      # "damage" after the backup
    conn.close()
    assert _scalar(mgr, "SELECT count(*) FROM products") == 15
    known = mg.revision_checker(mg.alembic_config(mgr.database_url()))
    res = backups.restore_to_live(Path(info.path), revision_ok=known)
    assert _scalar(mgr, "SELECT count(*) FROM products") == 20 and res.report.ok
    assert res.previous_database in mgr.list_databases() and _scalar(mgr, "SELECT count(*) FROM products", res.previous_database) == 15
    assert res.safety_backup and Path(res.safety_backup).is_file() and "pre-restore" in res.safety_backup
    mgr.drop_database(res.previous_database)
    assert mgr.list_databases() == ["medverse"]


def test_retention_and_scheduler_on_real_backups(mgr, backups):
    before = len(backups.list_backups())
    assert backups.backup_if_due(24) is None and len(backups.list_backups()) == before       # a recent one exists
    sched = BackupScheduler(backups, max_age_hours=0.0000001, check_every_minutes=60)
    assert sched.run_once() is not None
    from app.desktop.backup import RetentionPolicy
    backups.apply_retention(RetentionPolicy(keep_scheduled=1, keep_pre_migrate=1, keep_pre_restore=1, keep_manual=2))
    left = backups.list_backups()
    assert len([b for b in left if b.reason == "manual"]) == 2 and len([b for b in left if b.reason == "scheduled"]) == 1
    assert all(backups.verify_backup(Path(b.path)) == [] for b in left)


def test_a_backup_made_while_another_session_writes_is_still_consistent(mgr, backups):
    """The manifest counts and the dump come from ONE snapshot, so a write during the backup cannot make them disagree."""
    stop = False
    import threading

    def writer():
        c = mgr.connect(autocommit=True)
        i = 0
        while not stop:
            with c.cursor() as cur:
                cur.execute("INSERT INTO customers (client_id, name, mobile) SELECT id, 'Live', %s FROM clients LIMIT 1", (f"77{i:08d}",))
            i += 1
        c.close()

    t = threading.Thread(target=writer)
    t.start()
    try:
        time.sleep(0.3)
        info = backups.create_backup("manual")
    finally:
        stop = True
        t.join()
    res = backups.restore_to_new_database(Path(info.path), "medverse_snapshot_check")
    try:
        assert res.report.row_counts["customers"] == info.row_counts["customers"]
    finally:
        mgr.drop_database("medverse_snapshot_check")


# ── 4. connection recovery with the REAL application engine ─────────────────────────────

_ENGINE_PROBE = textwrap.dedent('''
    import os, sys, time
    from pathlib import Path
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError
    from app.database import engine, SessionLocal          # DEPLOY_MODE=single: DATABASE_URL comes from db.key
    flag = Path(os.environ["PROBE_DIR"])
    def wait(name):
        while not (flag / name).exists():
            time.sleep(0.1)
    # phase A: an idle pooled connection, then PostgreSQL restarts under it
    with engine.connect() as c:
        assert c.execute(text("select 1")).scalar() == 1
    (flag / "A_ready").write_text("x"); wait("A_go")
    with engine.connect() as c:
        assert c.execute(text("select 1")).scalar() == 1
    print("A_OK idle pooled connection recovered", flush=True)
    # phase B: a transaction that is open while PostgreSQL restarts
    db = SessionLocal()
    db.execute(text("select 1"))
    (flag / "B_ready").write_text("x"); wait("B_go")
    try:
        db.execute(text("select 2")); print("B_UNEXPECTED_SUCCESS", flush=True)
    except OperationalError:
        print("B_OK in-flight transaction failed as expected", flush=True)
    db.rollback(); db.close()
    with engine.connect() as c:
        assert c.execute(text("select 3")).scalar() == 3
    print("B_OK next request works", flush=True)
''')


def test_the_real_app_engine_survives_a_postgresql_restart(mgr, tmp_path):
    probe_dir = tmp_path / "probe"
    probe_dir.mkdir()
    env = dict(os.environ, DEPLOY_MODE="single", PROBE_DIR=str(probe_dir), **mgr.test_env)
    env.pop("DATABASE_URL", None)
    env.pop("SECRET_KEY", None)
    p = subprocess.Popen([sys.executable, "-c", _ENGINE_PROBE], cwd=BACKEND, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def wait(name, timeout=60):
        end = time.time() + timeout
        while not (probe_dir / name).exists():
            assert p.poll() is None, p.stdout.read()
            assert time.time() < end, f"probe never reached {name}"
            time.sleep(0.1)

    try:
        wait("A_ready")
        mgr.restart()
        (probe_dir / "A_go").write_text("x")
        wait("B_ready")
        mgr.restart()
        (probe_dir / "B_go").write_text("x")
        out, _ = p.communicate(timeout=60)
    finally:
        if p.poll() is None:
            p.kill()
    assert p.returncode == 0, out
    assert "A_OK" in out and "B_OK in-flight transaction failed as expected" in out and "B_OK next request works" in out and "UNEXPECTED" not in out


# ── 5. crashes, stale pid file, port clash ───────────────────────────────────────────────

def _wait_dead(pid, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX signals; the Windows equivalent is a manual test")
def test_kill_9_of_the_postmaster_is_recovered_on_the_next_start_without_losing_committed_data(mgr):
    conn = mgr.connect(autocommit=True)
    with conn.cursor() as cur:
        cur.execute("INSERT INTO customers (client_id, name, mobile) SELECT id, 'Committed before crash', '7000000001' FROM clients LIMIT 1")
    conn.close()
    pid = mgr.status().pid
    os.kill(pid, signal.SIGKILL)
    assert _wait_dead(pid)
    assert mgr.s.pid_file.exists()                                  # the crash left the pid file behind
    assert mgr.status().running is False
    assert mgr.start() is True                                       # stale pid file removed, crash recovery runs
    assert _scalar(mgr, "SELECT count(*) FROM customers WHERE name = 'Committed before crash'") == 1


def test_a_fake_stale_pid_file_does_not_block_the_start(mgr):
    mgr.stop()
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    mgr.s.pid_file.write_text(f"{dead.pid}\n{mgr.s.pgdata}\n1\n{mgr.s.port}\n\n*\n  1  1\nready\n")
    assert mgr.start() is True and mgr.status().ready


def test_a_port_held_by_another_program_is_reported_clearly_and_start_works_after_it_is_freed(mgr):
    mgr.stop()
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)      # the old server's connections are still in TIME_WAIT
        s.bind(("127.0.0.1", mgr.s.port))
        s.listen(1)
        with pytest.raises(PgPortInUseError, match=str(mgr.s.port)):
            mgr.start()
    assert mgr.start() is True


def test_stop_and_restart_leave_the_data_intact(mgr):
    assert mgr.stop() is True and mgr.status().running is False and mgr.stop() is False
    mgr.start()
    mgr.restart()
    assert mgr.status().ready and _scalar(mgr, "SELECT count(*) FROM products") == 20


def test_a_lost_app_key_is_repaired_and_the_new_password_works(mgr):
    mgr.s.app_key_file.unlink()
    assert mgr.provision() is True
    assert _scalar(mgr, "SELECT 1") == 1
