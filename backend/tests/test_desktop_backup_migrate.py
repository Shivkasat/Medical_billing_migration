"""
Backup bookkeeping (retention, listing, scheduling, restore ordering), the migration decision logic and the ACL helper,
all WITHOUT a real PostgreSQL (S2b). The real thing is in test_desktop_pg_real.py (skipped unless MEDVERSE_TEST_PG_BIN is set).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import stat
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text

from app import runtime
from app.desktop import acl, backup as bk, cli, migrate as mg
from app.desktop.backup import BackupError, BackupInfo, BackupScheduler, BackupService, RetentionPolicy
from app.desktop.pg_manager import PgError

T0 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)


def _svc(tmp_path, **mgr_attrs):
    mgr_attrs.setdefault("exe", lambda name: name)
    mgr_attrs.setdefault("_run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""))
    mgr = SimpleNamespace(s=SimpleNamespace(app_db="medverse", paths=SimpleNamespace(data=tmp_path, backups=tmp_path / "b")), **mgr_attrs)
    return BackupService(mgr, tmp_path / "b")


def _fake_backup(svc: BackupService, when: datetime, reason: str, rev="0023", content=b"dump") -> BackupInfo:
    svc.dir.mkdir(parents=True, exist_ok=True)
    name = f"medverse_{when.strftime('%Y%m%d_%H%M%S')}_{reason}_r{rev}"
    dump = svc.dir / f"{name}.dump"
    dump.write_bytes(content)
    info = BackupInfo(path=str(dump), created_utc=when.isoformat(), reason=reason, alembic_revision=rev, server_version="16.4",
                      size_bytes=len(content), sha256=hashlib.sha256(content).hexdigest(), row_counts={"products": 3})
    dump.with_suffix(".json").write_text(json.dumps(info.__dict__))
    return info


# ── schema dump normalisation ───────────────────────────────────────────────────

def test_normalize_drops_comments_restrict_tokens_and_blank_lines():
    raw = "--\n-- Dumped from database\n--\n\\restrict AbCd123\n\nCREATE TABLE a (id int);   \n\n\\unrestrict AbCd123\n"
    assert bk.normalize_schema_dump(raw) == "CREATE TABLE a (id int);"


def test_literal_varchar_array_cast_survives_postgres_restore_deparsing():
    original = "CHECK (reason = ANY ((ARRAY['sale'::character varying, 'refund'::character varying])::text[]))"
    restored = "CHECK (reason = ANY (ARRAY[('sale'::character varying)::text, ('refund'::character varying)::text]))"
    assert bk.normalize_schema_dump(original) == bk.normalize_schema_dump(restored)
    assert bk.normalize_schema_dump(original) != bk.normalize_schema_dump(restored.replace("refund", "adjustment"))
    assert bk.normalize_schema_dump(original) != bk.normalize_schema_dump(original.replace("text[]", "integer[]"))


def test_two_dumps_that_differ_only_in_the_restrict_token_compare_equal():
    a = "\\restrict TOKEN1\nCREATE TABLE a (id int);\n\\unrestrict TOKEN1\n"
    b = "\\restrict TOKEN2\nCREATE TABLE a (id int);\n\\unrestrict TOKEN2\n"
    assert bk.normalize_schema_dump(a) == bk.normalize_schema_dump(b)
    assert bk.normalize_schema_dump(a) != bk.normalize_schema_dump(b.replace("int", "text"))


# ── listing, retention, due ──────────────────────────────────────────────────────

def test_list_backups_is_oldest_first_and_ignores_orphans_and_bad_manifests(tmp_path):
    svc = _svc(tmp_path)
    b2 = _fake_backup(svc, T0 + timedelta(days=2), "scheduled")
    b1 = _fake_backup(svc, T0, "manual")
    (svc.dir / "medverse_20261105_000000_manual_r0023.json").write_text(json.dumps(b1.__dict__))   # manifest without a dump
    (svc.dir / "medverse_20261106_000000_manual_r0023.json").write_text("{not json")
    (svc.dir / "medverse_20261107_000000_manual_r0023.dump").write_bytes(b"dump without manifest")
    assert [Path(b.path).name for b in svc.list_backups()] == [Path(b1.path).name, Path(b2.path).name]


def test_retention_keeps_the_newest_n_per_reason_and_never_touches_manual_by_default(tmp_path):
    svc = _svc(tmp_path)
    for d in range(20):
        _fake_backup(svc, T0 + timedelta(days=d), "scheduled")
    for d in range(8):
        _fake_backup(svc, T0 + timedelta(days=d, hours=1), "pre-migrate")
    manual = [_fake_backup(svc, T0 + timedelta(days=d, hours=2), "manual") for d in range(30)]
    gone = svc.apply_retention(RetentionPolicy(keep_scheduled=14, keep_pre_migrate=5))
    left = svc.list_backups()
    assert len(gone) == 6 + 3 and len([b for b in left if b.reason == "scheduled"]) == 14
    assert len([b for b in left if b.reason == "pre-migrate"]) == 5 and len([b for b in left if b.reason == "manual"]) == len(manual)
    newest_scheduled = max((b for b in left if b.reason == "scheduled"), key=lambda b: b.created_utc)
    assert newest_scheduled.created_utc == (T0 + timedelta(days=19)).isoformat()
    assert not list(svc.dir.glob("*.dump")) == [] and len(list(svc.dir.glob("*.json"))) == len(left)   # dump + manifest go together


def test_retention_never_deletes_the_only_backup_even_with_a_limit_of_zero(tmp_path):
    svc = _svc(tmp_path)
    _fake_backup(svc, T0, "scheduled")
    assert svc.apply_retention(RetentionPolicy(keep_scheduled=0)) == []
    assert len(svc.list_backups()) == 1


def test_retention_never_deletes_the_newest_backup_overall(tmp_path):
    svc = _svc(tmp_path)
    _fake_backup(svc, T0, "scheduled")
    newest = _fake_backup(svc, T0 + timedelta(days=1), "scheduled")
    svc.apply_retention(RetentionPolicy(keep_scheduled=0))
    assert [b.path for b in svc.list_backups()] == [newest.path]


def test_backup_if_due_skips_a_young_backup_and_makes_one_when_old(tmp_path, monkeypatch):
    svc = _svc(tmp_path)
    _fake_backup(svc, T0, "pre-migrate")
    monkeypatch.setattr(svc, "verify_backup", lambda path: [])
    made = []
    monkeypatch.setattr(svc, "create_backup", lambda reason, now=None: made.append((reason, now)) or SimpleNamespace(path="x"))
    monkeypatch.setattr(svc, "apply_retention", lambda *a, **k: [])
    assert svc.backup_if_due(24, now=T0 + timedelta(hours=23)) is None and not made
    assert svc.backup_if_due(24, now=T0 + timedelta(hours=25)) is not None and made[0][0] == "scheduled"


def test_backup_if_due_on_an_empty_folder_makes_the_first_backup(tmp_path, monkeypatch):
    svc = _svc(tmp_path)
    monkeypatch.setattr(svc, "create_backup", lambda reason, now=None: SimpleNamespace(path="first"))
    monkeypatch.setattr(svc, "apply_retention", lambda *a, **k: [])
    assert svc.backup_if_due(24).path == "first"


def test_unknown_backup_reason_is_refused(tmp_path):
    with pytest.raises(BackupError):
        _svc(tmp_path).create_backup("because")


def test_partial_files_older_than_an_hour_are_cleaned_up_young_ones_kept(tmp_path):
    svc = _svc(tmp_path)
    svc.dir.mkdir(parents=True)
    old, young = svc.dir / "a.dump.part", svc.dir / "b.dump.part"
    old.write_bytes(b"x")
    young.write_bytes(b"x")
    past = time.time() - 7200
    os.utime(old, (past, past))
    svc._cleanup_partials()
    assert not old.exists() and young.exists()


# ── verify ───────────────────────────────────────────────────────────────────────

def test_verify_detects_a_changed_file_and_an_unreadable_archive(tmp_path):
    ok = SimpleNamespace(returncode=0, stderr="", stdout="")
    bad = SimpleNamespace(returncode=1, stderr="not a valid archive", stdout="")
    svc = _svc(tmp_path, exe=lambda n: n, _run=lambda *a, **k: ok)
    info = _fake_backup(svc, T0, "manual", content=b"original")
    assert svc.verify_backup(Path(info.path)) == []
    Path(info.path).write_bytes(b"tampered")
    assert any("checksum" in p for p in svc.verify_backup(Path(info.path)))
    svc.m._run = lambda *a, **k: bad
    assert any("cannot read the archive" in p for p in svc.verify_backup(Path(info.path)))
    assert svc.verify_backup(tmp_path / "missing.dump")[0].endswith("does not exist")


# ── restore ordering (stub manager records what happens) ─────────────────────────────

class Rec:
    def __init__(self, live_exists=True):
        self.events, self.live_exists = [], live_exists
        self.s = SimpleNamespace(app_db="medverse", paths=SimpleNamespace(data=Path("."), backups=Path(".")))

    def database_exists(self, name):
        return self.live_exists if name == "medverse" else False

    def swap_databases(self, new_live, old):
        self.events.append(("swap", new_live, old))

    def drop_database(self, name):
        self.events.append(("drop", name))


def _restore_svc(tmp_path, rec, monkeypatch, *, restore_ok=True):
    rec.s.paths.data = tmp_path
    svc = BackupService(rec, tmp_path / "b")
    monkeypatch.setattr(svc, "verify_backup", lambda d: [])
    monkeypatch.setattr(svc, "create_backup", lambda reason, now=None: rec.events.append(("backup", reason)) or SimpleNamespace(path="safety.dump"))

    def fake_restore(dump, name, revision_ok=None, now=None):
        rec.events.append(("restore", name))
        if not restore_ok:
            raise BackupError("restore failed")
        return bk.RestoreResult(name, bk.IntegrityReport(name, True, "0023", {}))

    monkeypatch.setattr(svc, "restore_to_new_database", fake_restore)
    return svc


def test_restore_to_live_takes_a_safety_backup_first_then_restores_then_swaps(tmp_path, monkeypatch):
    rec = Rec()
    res = _restore_svc(tmp_path, rec, monkeypatch).restore_to_live(Path("x.dump"), now=T0)
    assert [e[0] for e in rec.events] == ["backup", "restore", "swap"] and rec.events[0] == ("backup", "pre-restore")
    assert rec.events[2][0] == "swap"
    assert rec.events[2][1].startswith("medverse_restore_20261101_100000_")
    assert rec.events[2][2].startswith("medverse_before_restore_20261101_100000_")
    assert res.database == "medverse" and res.previous_database == rec.events[2][2] and res.safety_backup == "safety.dump"


def test_a_failed_restore_leaves_the_live_database_untouched(tmp_path, monkeypatch):
    rec = Rec()
    with pytest.raises(BackupError):
        _restore_svc(tmp_path, rec, monkeypatch, restore_ok=False).restore_to_live(Path("x.dump"), now=T0)
    assert not any(e[0] == "swap" for e in rec.events)


def test_a_failed_safety_backup_stops_everything(tmp_path, monkeypatch):
    rec = Rec()
    svc = _restore_svc(tmp_path, rec, monkeypatch)
    monkeypatch.setattr(svc, "create_backup", lambda reason, now=None: (_ for _ in ()).throw(BackupError("disk full")))
    with pytest.raises(BackupError, match="disk full"):
        svc.restore_to_live(Path("x.dump"), now=T0)
    assert rec.events == []


def test_a_failed_swap_drops_the_restored_copy(tmp_path, monkeypatch):
    rec = Rec()
    svc = _restore_svc(tmp_path, rec, monkeypatch)
    rec.swap_databases = lambda *a: (_ for _ in ()).throw(PgError("rename failed"))
    with pytest.raises(PgError):
        svc.restore_to_live(Path("x.dump"), now=T0)
    assert rec.events[-1] == ("drop", next(e[1] for e in rec.events if e[0] == "restore"))


def test_restore_to_live_refuses_a_damaged_backup_before_doing_anything(tmp_path, monkeypatch):
    rec = Rec()
    svc = _restore_svc(tmp_path, rec, monkeypatch)
    monkeypatch.setattr(svc, "verify_backup", lambda d: ["the file does not match the checksum"])
    with pytest.raises(BackupError, match="checksum"):
        svc.restore_to_live(Path("x.dump"), now=T0)
    assert rec.events == []


def test_restore_into_a_new_database_refuses_the_live_name(tmp_path, monkeypatch):
    rec = Rec()
    rec.s.paths.data = tmp_path
    svc = BackupService(rec, tmp_path / "b")
    monkeypatch.setattr(svc, "verify_backup", lambda d: [])
    with pytest.raises(BackupError, match="never writes into the live database"):
        svc.restore_to_new_database(Path("x.dump"), "medverse")


# ── scheduler ──────────────────────────────────────────────────────────────────────────

def test_scheduler_run_once_logs_and_swallows_errors(tmp_path, caplog):
    seen = []
    svc = SimpleNamespace(backup_if_due=lambda h: (_ for _ in ()).throw(BackupError("disk full")))
    sched = BackupScheduler(svc, on_error=seen.append)
    with caplog.at_level(logging.ERROR, logger="medverse.backup"):
        assert sched.run_once() is None
    assert len(seen) == 1 and "disk full" in caplog.text


def test_scheduler_thread_runs_and_stops_promptly():
    calls = []
    svc = SimpleNamespace(backup_if_due=lambda h: calls.append(h))
    sched = BackupScheduler(svc, max_age_hours=12, check_every_minutes=0.0005)
    sched.start()
    time.sleep(0.3)
    sched.stop()
    assert calls and calls[0] == 12 and not sched._thread.is_alive()


# ── migration decisions (SQLite stands in for the database; Alembic itself is replaced by `upgrade`) ────────────

class StubMgr:
    def __init__(self, url):
        self.url = url
        self.s = SimpleNamespace(paths=SimpleNamespace(backups=Path(".")))
        self.locked = []

    def database_url(self):
        return self.url

    def connect(self, *a, **k):
        outer = self

        class C:
            def cursor(self):
                return self

            def __enter__(self):
                return self

            def __exit__(self, *e):
                return False

            def execute(self, q, p=None):
                outer.locked.append(q)

            def fetchone(self):
                return (True,)

            def close(self):
                pass

        return C()

    def _scrub(self, t):
        return t


def _sqlite_db(tmp_path, revision=None, tables=("products",)):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    eng = create_engine(url)
    with eng.begin() as c:
        for t in tables:
            c.execute(text(f"CREATE TABLE {t} (id integer)"))
        if revision:
            c.execute(text("CREATE TABLE alembic_version (version_num varchar(32) not null)"))
            c.execute(text("INSERT INTO alembic_version VALUES (:r)"), {"r": revision})
    eng.dispose()
    return url


def _stamp(url, rev):
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num varchar(32) not null)"))
        c.execute(text("DELETE FROM alembic_version"))
        c.execute(text("INSERT INTO alembic_version VALUES (:r)"), {"r": rev})
    eng.dispose()


class Backups:
    def __init__(self, fail=False, problems=()):
        self.made, self.fail, self.problems = [], fail, list(problems)

    def create_backup(self, reason):
        if self.fail:
            raise BackupError("disk full")
        self.made.append(reason)
        return BackupInfo(path="/b/pre.dump", created_utc="x", reason=reason, alembic_revision="0022", server_version="16",
                          size_bytes=1, sha256="x")

    def verify_backup(self, p):
        return self.problems


HEAD = mg.head_revision(mg.alembic_config("sqlite://"))


def test_the_program_has_exactly_one_migration_head():
    assert HEAD and mg.revision_checker(mg.alembic_config("sqlite://"))(HEAD)


def test_alembic_config_has_no_file_so_env_py_cannot_replace_the_service_log_handlers():
    cfg = mg.alembic_config("postgresql://u:p%w@h/db")
    assert cfg.config_file_name is None
    assert cfg.get_main_option("sqlalchemy.url") == "postgresql://u:p%w@h/db"


def test_known_and_unknown_revisions():
    known = mg.revision_checker(mg.alembic_config("sqlite://"))
    assert known("0001") and known(HEAD) and not known("zz_from_the_future") and not known("")


def test_database_at_head_changes_nothing_and_takes_no_backup(tmp_path):
    url, b = _sqlite_db(tmp_path, HEAD), Backups()
    res = mg.migrate_to_head(StubMgr(url), b, upgrade=lambda c, r: pytest.fail("must not run"))
    assert (res.migrated, res.backup, b.made) == (False, None, [])


def test_a_database_behind_head_is_backed_up_first_then_upgraded(tmp_path):
    url, b, order = _sqlite_db(tmp_path, "0022"), Backups(), []
    b.create_backup = (lambda orig: lambda reason: order.append("backup") or orig(reason))(b.create_backup)
    res = mg.migrate_to_head(StubMgr(url), b, upgrade=lambda c, r: (order.append("upgrade"), _stamp(url, HEAD)))
    assert order == ["backup", "upgrade"] and res.migrated and res.backup.path == "/b/pre.dump" and not res.fresh_database
    assert (res.from_revision, res.to_revision) == ("0022", HEAD)


def test_a_brand_new_empty_database_is_migrated_without_a_backup(tmp_path):
    url, b = _sqlite_db(tmp_path, tables=()), Backups()
    res = mg.migrate_to_head(StubMgr(url), b, upgrade=lambda c, r: _stamp(url, HEAD))
    assert res.fresh_database and res.migrated and b.made == []


def test_a_failed_backup_means_the_migration_never_starts(tmp_path):
    url = _sqlite_db(tmp_path, "0022")
    with pytest.raises(mg.MigrationFailed, match="NOT changed") as e:
        mg.migrate_to_head(StubMgr(url), Backups(fail=True), upgrade=lambda c, r: pytest.fail("must not run"))
    assert e.value.now_revision == "0022"


def test_an_unreadable_backup_means_the_migration_never_starts(tmp_path):
    url = _sqlite_db(tmp_path, "0022")
    with pytest.raises(mg.MigrationFailed, match="NOT changed"):
        mg.migrate_to_head(StubMgr(url), Backups(problems=["checksum"]), upgrade=lambda c, r: pytest.fail("must not run"))


def test_a_failed_upgrade_reports_backup_and_revisions_and_keeps_the_backup(tmp_path):
    url = _sqlite_db(tmp_path, "0022")

    def boom(c, r):
        raise RuntimeError("column already exists")

    with pytest.raises(mg.MigrationFailed) as e:
        mg.migrate_to_head(StubMgr(url), Backups(), upgrade=boom)
    msg = str(e.value)
    assert "must not start" in msg and "/b/pre.dump" in msg and "column already exists" in msg and "0022" in msg
    assert (e.value.backup, e.value.from_revision, e.value.now_revision) == ("/b/pre.dump", "0022", "0022")


def test_an_upgrade_that_ends_short_of_head_is_a_failure(tmp_path):
    url = _sqlite_db(tmp_path, "0022")
    with pytest.raises(mg.MigrationFailed, match="not " + HEAD):
        mg.migrate_to_head(StubMgr(url), Backups(), upgrade=lambda c, r: None)


def test_data_from_a_newer_version_is_refused_and_nothing_is_touched(tmp_path):
    url, b = _sqlite_db(tmp_path, "9999_from_the_future"), Backups()
    with pytest.raises(mg.DatabaseNewerThanProgram, match="newer version"):
        mg.migrate_to_head(StubMgr(url), b, upgrade=lambda c, r: pytest.fail("must not run"))
    assert b.made == []


def test_the_migration_holds_an_advisory_lock(tmp_path):
    url, m = _sqlite_db(tmp_path, "0022"), None
    m = StubMgr(url)
    mg.migrate_to_head(m, Backups(), upgrade=lambda c, r: _stamp(url, HEAD))
    assert any("pg_try_advisory_lock" in q for q in m.locked)


def test_running_alembic_from_python_leaves_the_root_log_handlers_alone(tmp_path):
    """The real env.py + real upgrade on a scratch SQLite file: handlers of the process must survive (no fileConfig)."""
    url = f"sqlite:///{tmp_path / 'real.db'}"
    marker = logging.NullHandler()
    root = logging.getLogger()
    root.addHandler(marker)
    before = list(root.handlers)
    try:
        from alembic import command
        command.upgrade(mg.alembic_config(url), "head")
    finally:
        after = list(root.handlers)
        root.removeHandler(marker)
    assert after == before
    assert mg.database_state(url) == (True, HEAD)


# ── ACL helper ─────────────────────────────────────────────────────────────────────────

def test_icacls_arguments_lock_the_folder_to_system_admins_and_the_service_account(tmp_path):
    argv = acl.icacls_arguments(tmp_path, "NT SERVICE\\Medverse")
    assert argv[:4] == ["icacls.exe", str(tmp_path), "/inheritance:r", "/grant:r"]
    assert argv[4:] == ["*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", "NT SERVICE\\Medverse:(OI)(CI)M"]
    assert "Users" not in " ".join(argv) and "Everyone" not in " ".join(argv)


def test_icacls_without_a_service_account_grants_only_system_and_admins(tmp_path):
    assert acl.icacls_arguments(tmp_path)[4:] == ["*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"]


@pytest.mark.parametrize("bad", ['x:(OI)(CI)F,Everyone', 'a"b', "a\nb", "a(b)", "a:b"])
def test_account_names_with_special_characters_are_refused(tmp_path, bad):
    with pytest.raises(acl.AclError):
        acl.icacls_arguments(tmp_path, bad)


def test_restrict_dir_on_windows_runs_icacls_without_a_shell(tmp_path):
    seen = {}

    def run(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    out = acl.restrict_dir(tmp_path / "config", service_account="NT SERVICE\\Medverse", is_windows=True, run=run)
    assert out == seen["argv"] and isinstance(seen["argv"], list) and "shell" not in seen["kw"]


def test_icacls_failure_is_an_error_with_the_output(tmp_path):
    run = lambda argv, **kw: SimpleNamespace(returncode=1332, stdout="", stderr="No mapping between account names and security IDs")
    with pytest.raises(acl.AclError, match="No mapping"):
        acl.restrict_dir(tmp_path, service_account="NT SERVICE\\Nothing", is_windows=True, run=run)


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits")
def test_restrict_dir_on_posix_sets_mode_0700(tmp_path):
    d = tmp_path / "config"
    acl.restrict_dir(d, is_windows=False)
    assert stat.S_IMODE(d.stat().st_mode) == 0o700


def test_harden_install_dirs_covers_config_data_backups_and_license(tmp_path):
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path)})
    calls = []
    run = lambda argv, **kw: calls.append(argv[1]) or SimpleNamespace(returncode=0, stdout="", stderr="")
    acl.harden_install_dirs(paths, service_account="NT SERVICE\\Medverse", is_windows=True, run=run)
    assert calls == [str(paths.config), str(paths.data), str(paths.backups), str(paths.license)]


# ── command line ────────────────────────────────────────────────────────────────────────

def test_cli_refuses_cloud_mode(monkeypatch, capsys):
    monkeypatch.setenv("DEPLOY_MODE", "cloud")
    assert cli.main(["--pg-bin", "/x", "status"]) == 1
    assert "not allowed" in capsys.readouterr().err


@pytest.mark.parametrize("exc,code", [(mg.MigrationFailed("m", backup="b", from_revision="1", now_revision="1"), 3),
                                      (mg.DatabaseNewerThanProgram("newer"), 3), (PgError("x"), 1)])
def test_cli_exit_codes(monkeypatch, exc, code):
    monkeypatch.setattr(cli, "run", lambda a: (_ for _ in ()).throw(exc))
    assert cli.main(["status"]) == code


def test_cli_db_url_never_prints_the_password(monkeypatch, capsys):
    mgr = SimpleNamespace(database_url=lambda: "postgresql://medverse:secretsecret@127.0.0.1:54329/medverse")
    monkeypatch.setattr(cli, "_bootstrap", lambda a: (mgr, None))
    monkeypatch.setattr(cli, "BackupService", lambda m: SimpleNamespace())
    assert cli.main(["db-url"]) == 0
    out = capsys.readouterr().out
    assert "secretsecret" not in out and "***" in out


def test_cli_restore_replace_live_needs_yes(monkeypatch):
    monkeypatch.setattr(cli, "_bootstrap", lambda a: (SimpleNamespace(database_url=lambda: "sqlite://"), None))
    monkeypatch.setattr(cli, "BackupService", lambda m: SimpleNamespace())
    assert cli.main(["restore", "--file", "x.dump", "--replace-live"]) == 1


def test_cli_drop_db_only_touches_medverse_names(monkeypatch, capsys):
    dropped = []
    mgr = SimpleNamespace(drop_database=dropped.append)
    monkeypatch.setattr(cli, "_bootstrap", lambda a: (mgr, None))
    monkeypatch.setattr(cli, "BackupService", lambda m: SimpleNamespace())
    assert cli.main(["drop-db", "postgres"]) == 1 and dropped == []
    assert cli.main(["drop-db", "medverse_restore_x"]) == 0 and dropped == ["medverse_restore_x"]
