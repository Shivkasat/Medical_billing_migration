"""
app/desktop/pg_manager.py with subprocess, psycopg2 and sockets MOCKED (S2b). Nothing here starts a real PostgreSQL;
the real-server behaviour is covered by test_desktop_pg_real.py (skipped unless MEDVERSE_TEST_PG_BIN is set).
"""
from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path
from types import SimpleNamespace

import psycopg2
import pytest

from app import config, runtime
from app.desktop import pg_manager as pgm
from app.desktop.pg_manager import (PgBinariesError, PgCommandError, PgError, PgNotInitializedError, PgPasswordError,
                                    PgPortInUseError, PgSettings, PgStartError, PostgresManager)

PW = "a" * 64


def _cp(rc=0, out="", err=""):
    return subprocess.CompletedProcess([], rc, out, err)


def _make_bin(tmp_path: Path) -> Path:
    b = tmp_path / "pgbin"
    b.mkdir()
    for n in ("initdb", "pg_ctl", "postgres", "pg_dump", "pg_restore"):
        (b / pgm._exe(n)).write_text("x")
    return b


@pytest.fixture()
def mgr(tmp_path, monkeypatch):
    monkeypatch.delenv("MEDVERSE_PG_PORT", raising=False)
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "home")})
    paths.ensure()
    m = PostgresManager(PgSettings(bin_dir=_make_bin(tmp_path), paths=paths))
    m.calls = []
    return m


class FakePg:
    """Stands in for subprocess.run: records argv + env and answers by program name."""

    def __init__(self, mgr, *, version="postgres (PostgreSQL) 16.4", initdb_rc=0, initdb_err="", ctl_status=3, ctl_start_rc=0,
                 ctl_start_err="", ctl_stop_rc=0):
        self.mgr, self.version = mgr, version
        self.initdb_rc, self.initdb_err = initdb_rc, initdb_err
        self.ctl_status, self.ctl_start_rc, self.ctl_start_err, self.ctl_stop_rc = ctl_status, ctl_start_rc, ctl_start_err, ctl_stop_rc
        self.calls = []
        self.initdb_attempts = 0

    def __call__(self, argv, env=None, **kw):
        name = Path(argv[0]).stem
        self.calls.append((list(argv), dict(env or {})))
        if name == "postgres":
            return _cp(0, self.version)
        if name == "initdb":
            self.initdb_attempts += 1
            rc, err = self.initdb_rc, self.initdb_err
            if callable(self.initdb_rc):
                rc, err = self.initdb_rc(self.initdb_attempts)
            if rc == 0:
                scratch = Path(argv[argv.index("-D") + 1])
                scratch.mkdir(parents=True)
                (scratch / "PG_VERSION").write_text("16\n")
            return _cp(rc, "", err)
        if name == "pg_ctl":
            sub = argv[1]
            if sub == "status":
                return _cp(self.ctl_status)
            if sub == "start":
                return _cp(self.ctl_start_rc, "", self.ctl_start_err)
            if sub == "stop":
                return _cp(self.ctl_stop_rc)
        raise AssertionError(f"unexpected program {argv}")

    def argv_of(self, name, sub=None):
        return [a for a, _ in self.calls if Path(a[0]).stem == name and (sub is None or a[1] == sub)]


@pytest.fixture()
def fake(mgr, monkeypatch):
    f = FakePg(mgr)
    monkeypatch.setattr(pgm.subprocess, "run", f)
    return f


# ── small pure helpers ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [(None, 54329), ("", 54329), ("  ", 54329), ("55000", 55000), (" 1024 ", 1024)])
def test_parse_port_ok(raw, expected):
    assert pgm.parse_port(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "80", "70000", "-1", "54329.5"])
def test_parse_port_rejects_bad_values(raw):
    with pytest.raises(PgError):
        pgm.parse_port(raw)


@pytest.mark.parametrize("name", ["medverse_restore_20261111", "a", "x" * 63])
def test_identifier_accepts_plain_names(name):
    assert pgm.check_identifier(name) == name


@pytest.mark.parametrize("name", ["", "Medverse", "1abc", "a-b", 'a"; drop database x; --', "a b", "x" * 64, "ümlaut"])
def test_identifier_rejects_everything_else(name):
    with pytest.raises(PgError):
        pgm.check_identifier(name)


def test_redact_url_hides_the_password():
    url = pgm.build_url("medverse", "p@ss:w/rd", "127.0.0.1", 54329, "medverse")
    assert "p@ss" not in url and "p%40ss%3Aw%2Frd" in url      # special characters are percent-encoded, so the URL stays parseable
    assert pgm.redact_url(url) == "postgresql://medverse:***@127.0.0.1:54329/medverse"


def test_port_in_use_sees_a_listener_and_a_free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        assert pgm.port_in_use("127.0.0.1", port) is True
    assert pgm.port_in_use("127.0.0.1", port) is False


def test_pid_file_reader(tmp_path):
    f = tmp_path / "postmaster.pid"
    assert pgm.read_pid_file_pid(f) is None
    f.write_text("1234\n/data\n")
    assert pgm.read_pid_file_pid(f) == 1234
    f.write_text("garbage\n")
    assert pgm.read_pid_file_pid(f) is None


def test_settings_need_a_bin_folder_and_read_the_port(tmp_path):
    with pytest.raises(PgBinariesError, match="MEDVERSE_PG_BIN"):
        PgSettings.from_environment({"MEDVERSE_HOME": str(tmp_path)})
    s = PgSettings.from_environment({"MEDVERSE_HOME": str(tmp_path), "MEDVERSE_PG_BIN": str(tmp_path), "MEDVERSE_PG_PORT": "55001"})
    assert s.port == 55001 and s.pgdata == tmp_path / "data" / "pgdata"
    assert s.admin_key_file == tmp_path / "config" / "pg_admin.key" and s.app_key_file == tmp_path / "config" / "db.key"


# ── the managed DATABASE_URL (used by config.py) ──────────────────────────────────

def test_read_database_url_is_none_without_a_key_file_and_never_creates_one(tmp_path):
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path)})
    assert pgm.read_database_url(paths, {}) is None
    assert not (tmp_path / "config" / "db.key").exists()


def test_read_database_url_builds_the_loopback_url_with_the_port(tmp_path):
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path)})
    paths.ensure()
    (paths.config / "db.key").write_text(PW + "\n")
    assert pgm.read_database_url(paths, {}) == f"postgresql://medverse:{PW}@127.0.0.1:54329/medverse"
    assert pgm.read_database_url(paths, {"MEDVERSE_PG_PORT": "55002"}).endswith("@127.0.0.1:55002/medverse")


def test_read_database_url_refuses_a_damaged_key(tmp_path):
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path)})
    paths.ensure()
    (paths.config / "db.key").write_text("short")
    with pytest.raises(PgPasswordError):
        pgm.read_database_url(paths, {})


@pytest.fixture()
def cfg_env(monkeypatch, tmp_path):
    for name in ("DEPLOY_MODE", "DATABASE_URL", "SECRET_KEY", "MEDVERSE_PG_PORT", "APP_ENV"):
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    monkeypatch.setattr(config, "BASE_DIR", fake_backend)
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DEPLOY_MODE", "single")
    return SimpleNamespace(mp=monkeypatch, config=tmp_path / "home" / "config")


def test_config_uses_the_managed_database_when_no_database_url_is_set(cfg_env):
    cfg_env.config.mkdir(parents=True)
    (cfg_env.config / "db.key").write_text(PW + "\n")
    config._prepare_environment()
    assert os.environ["DATABASE_URL"] == f"postgresql://medverse:{PW}@127.0.0.1:54329/medverse"


def test_config_explicit_database_url_still_wins_over_the_managed_one(cfg_env):
    cfg_env.config.mkdir(parents=True)
    (cfg_env.config / "db.key").write_text(PW + "\n")
    cfg_env.mp.setenv("DATABASE_URL", "sqlite:///explicit")
    config._prepare_environment()
    assert os.environ["DATABASE_URL"] == "sqlite:///explicit"


def test_config_without_db_key_still_reports_the_missing_database_url(cfg_env):
    with pytest.raises(RuntimeError, match="Missing required environment variables: DATABASE_URL"):
        config._prepare_environment()


def test_config_cloud_mode_never_looks_for_the_managed_database(cfg_env, tmp_path):
    cfg_env.mp.delenv("DEPLOY_MODE")
    cfg_env.config.mkdir(parents=True)
    (cfg_env.config / "db.key").write_text(PW + "\n")
    with pytest.raises(RuntimeError, match="Missing required environment variables"):
        config._prepare_environment()


# ── binaries ─────────────────────────────────────────────────────────────────────

def test_missing_binaries_are_named(tmp_path):
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path)})
    m = PostgresManager(PgSettings(bin_dir=tmp_path / "nothing", paths=paths))
    with pytest.raises(PgBinariesError, match="initdb"):
        m.check_binaries()


def test_only_postgresql_16_is_accepted(mgr, monkeypatch):
    monkeypatch.setattr(pgm.subprocess, "run", FakePg(mgr, version="postgres (PostgreSQL) 15.6"))
    with pytest.raises(PgBinariesError, match="16 is required"):
        mgr.binary_major()


def test_child_programs_do_not_inherit_stray_pg_variables(mgr, fake, monkeypatch):
    monkeypatch.setenv("PGPASSWORD", "leak")
    monkeypatch.setenv("PGHOST", "elsewhere")
    mgr.binary_major()
    env = fake.calls[-1][1]
    assert not [k for k in env if k.upper().startswith("PG")]


# ── initialize ───────────────────────────────────────────────────────────────────

def test_initialize_runs_initdb_safely_and_renames_the_scratch_folder(mgr, fake):
    assert mgr.initialize() is True
    argv = fake.argv_of("initdb")[0]
    assert argv[argv.index("-D") + 1] == str(mgr.s.pgdata_scratch)             # scratch first
    assert mgr.s.pgdata.joinpath("PG_VERSION").is_file() and not mgr.s.pgdata_scratch.exists()
    assert "--auth=scram-sha-256" in argv and argv[argv.index("-U") + 1] == "medverse_admin"
    assert "listen_addresses=127.0.0.1" in argv and "port=54329" in argv and "fsync=on" in argv
    assert "--no-instructions" in argv


def test_initdb_never_sees_a_password_on_its_command_line_and_the_pwfile_is_removed(mgr, fake):
    mgr.initialize()
    argv = fake.argv_of("initdb")[0]
    pw = mgr.s.admin_key_file.read_text().strip()
    assert len(pw) == 64 and not any(pw in a for a in argv)
    pwfile = next(a for a in argv if a.startswith("--pwfile=")).split("=", 1)[1]
    assert not os.path.exists(pwfile)
    assert not list(mgr.s.paths.config.glob(".initdb-*"))


def test_initialize_is_idempotent_and_keeps_the_admin_password(mgr, fake):
    assert mgr.initialize() is True
    first = mgr.s.admin_key_file.read_text()
    assert mgr.initialize() is False
    assert mgr.s.admin_key_file.read_text() == first
    assert fake.initdb_attempts == 1


def test_leftover_scratch_folder_of_an_interrupted_initdb_is_removed(mgr, fake):
    mgr.s.pgdata_scratch.mkdir(parents=True)
    (mgr.s.pgdata_scratch / "half-written").write_text("x")
    assert mgr.initialize() is True
    assert not mgr.s.pgdata_scratch.exists() and mgr.s.pgdata.joinpath("PG_VERSION").is_file()


def test_a_folder_that_is_not_a_cluster_is_never_touched(mgr, fake):
    mgr.s.pgdata.mkdir(parents=True)
    (mgr.s.pgdata / "somebody-elses-file.txt").write_text("keep me")
    with pytest.raises(PgNotInitializedError, match="not a PostgreSQL data folder"):
        mgr.initialize()
    assert (mgr.s.pgdata / "somebody-elses-file.txt").read_text() == "keep me"
    assert fake.initdb_attempts == 0


def test_a_cluster_of_another_major_version_is_refused(mgr, fake):
    mgr.s.pgdata.mkdir(parents=True)
    (mgr.s.pgdata / "PG_VERSION").write_text("14\n")
    with pytest.raises(PgBinariesError, match="made by PostgreSQL 14"):
        mgr.initialize()


def test_initdb_failure_cleans_up_and_hides_the_password(mgr, monkeypatch):
    f = FakePg(mgr, initdb_rc=1, initdb_err="boom")
    monkeypatch.setattr(pgm.subprocess, "run", f)
    with pytest.raises(PgCommandError, match="initdb failed"):
        mgr.initialize()
    assert not mgr.s.pgdata_scratch.exists() and not mgr.s.pgdata.exists()
    assert not list(mgr.s.paths.config.glob(".initdb-*"))


def test_initdb_falls_back_to_the_c_locale_when_the_build_has_no_icu(mgr, monkeypatch):
    f = FakePg(mgr, initdb_rc=lambda n: (1, "initdb: error: ICU is not supported in this build") if n == 1 else (0, ""))
    monkeypatch.setattr(pgm.subprocess, "run", f)
    assert mgr.initialize() is True
    first, second = f.argv_of("initdb")
    assert "--locale-provider=icu" in first and "--locale-provider=icu" not in second and "--locale=C" in second


def test_an_initdb_error_that_is_not_about_icu_is_not_retried(mgr, monkeypatch):
    f = FakePg(mgr, initdb_rc=1, initdb_err="could not create directory")
    monkeypatch.setattr(pgm.subprocess, "run", f)
    with pytest.raises(PgCommandError):
        mgr.initialize()
    assert f.initdb_attempts == 1


# ── start / stop ─────────────────────────────────────────────────────────────────

def _initialized(mgr):
    mgr.s.pgdata.mkdir(parents=True)
    (mgr.s.pgdata / "PG_VERSION").write_text("16\n")
    mgr.s.admin_key_file.write_text(PW + "\n")


def test_start_needs_an_initialised_cluster(mgr, fake):
    with pytest.raises(PgNotInitializedError):
        mgr.start()


def test_start_starts_pg_ctl_on_loopback_only_and_waits_for_ready(mgr, fake, monkeypatch):
    _initialized(mgr)
    monkeypatch.setattr(pgm, "port_in_use", lambda h, p: False)
    ready = iter([False, True])
    monkeypatch.setattr(mgr, "is_ready", lambda: next(ready))
    monkeypatch.setattr(pgm.time, "sleep", lambda s: None)
    assert mgr.start() is True
    argv = fake.argv_of("pg_ctl", "start")[0]
    opts = argv[argv.index("-o") + 1]
    assert "listen_addresses=127.0.0.1" in opts and "-p 54329" in opts and "-W" in argv
    assert str(mgr.s.pgdata) in argv and str(mgr.s.start_log) in argv


def test_start_when_already_running_and_ready_does_nothing(mgr, monkeypatch):
    _initialized(mgr)
    f = FakePg(mgr, ctl_status=0)
    monkeypatch.setattr(pgm.subprocess, "run", f)
    monkeypatch.setattr(mgr, "is_ready", lambda: True)
    assert mgr.start() is False
    assert not f.argv_of("pg_ctl", "start")


def test_a_stale_postmaster_pid_is_removed_before_starting(mgr, fake, monkeypatch):
    _initialized(mgr)
    mgr.s.pid_file.write_text("999999\n/data\n")
    monkeypatch.setattr(pgm, "port_in_use", lambda h, p: False)
    monkeypatch.setattr(mgr, "is_ready", lambda: True)
    assert mgr.start() is True
    assert not mgr.s.pid_file.exists()


def test_a_pid_file_of_a_running_server_is_not_removed(mgr, monkeypatch):
    _initialized(mgr)
    mgr.s.pid_file.write_text("4242\n/data\n")
    monkeypatch.setattr(pgm.subprocess, "run", FakePg(mgr, ctl_status=0))
    monkeypatch.setattr(mgr, "is_ready", lambda: True)
    mgr.start()
    assert mgr.s.pid_file.exists()


def test_port_in_use_gives_a_clear_error_and_starts_nothing(mgr, fake, monkeypatch):
    _initialized(mgr)
    monkeypatch.setattr(pgm, "port_in_use", lambda h, p: True)
    with pytest.raises(PgPortInUseError, match="54329.*MEDVERSE_PG_PORT"):
        mgr.start()
    assert not fake.argv_of("pg_ctl", "start")


def test_pg_ctl_failure_reports_the_log_tail_without_secrets(mgr, monkeypatch):
    _initialized(mgr)
    f = FakePg(mgr, ctl_start_rc=1, ctl_start_err=f"could not start (password {PW})")
    monkeypatch.setattr(pgm.subprocess, "run", f)
    monkeypatch.setattr(pgm, "port_in_use", lambda h, p: False)
    mgr.s.paths.logs.mkdir(parents=True, exist_ok=True)
    mgr.s.start_log.write_text("FATAL: data directory has wrong ownership\n")
    mgr.admin_password()                       # registers the secret for scrubbing
    with pytest.raises(PgStartError) as e:
        mgr.start()
    assert "wrong ownership" in str(e.value) and PW not in str(e.value)


def test_a_running_but_never_ready_postmaster_is_an_error_and_keeps_its_pid_file(mgr, monkeypatch):
    _initialized(mgr)
    mgr.s.pid_file.write_text("4242\n")
    monkeypatch.setattr(pgm.subprocess, "run", FakePg(mgr, ctl_status=0))
    monkeypatch.setattr(mgr, "is_ready", lambda: False)
    monkeypatch.setattr(pgm.time, "sleep", lambda s: None)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(pgm.time, "monotonic", lambda: next(clock))
    with pytest.raises(PgStartError):
        mgr.start()
    assert mgr.s.pid_file.exists()


def test_stop_when_not_running_is_a_no_op(mgr, monkeypatch):
    _initialized(mgr)
    f = FakePg(mgr, ctl_status=3)
    monkeypatch.setattr(pgm.subprocess, "run", f)
    assert mgr.stop() is False and not f.argv_of("pg_ctl", "stop")


def test_stop_uses_fast_mode_and_waits(mgr, monkeypatch):
    _initialized(mgr)
    f = FakePg(mgr, ctl_status=0)
    monkeypatch.setattr(pgm.subprocess, "run", f)
    monkeypatch.setattr(mgr, "is_ready", lambda: True)
    assert mgr.stop() is True
    argv = f.argv_of("pg_ctl", "stop")[0]
    assert argv[argv.index("-m") + 1] == "fast" and "-w" in argv


def test_stop_failure_is_reported_not_swallowed(mgr, monkeypatch):
    _initialized(mgr)
    monkeypatch.setattr(pgm.subprocess, "run", FakePg(mgr, ctl_status=0, ctl_stop_rc=1))
    monkeypatch.setattr(mgr, "is_ready", lambda: True)
    with pytest.raises(PgCommandError, match="did not stop"):
        mgr.stop()


def test_stop_rejects_an_unknown_mode(mgr):
    with pytest.raises(PgError):
        mgr.stop(mode="kill-it-all")


def test_status_of_an_uninitialised_install_is_not_running(mgr):
    st = mgr.status()
    assert (st.running, st.pid, st.ready) == (False, None, False)


def test_an_unexpected_pg_ctl_status_code_is_an_error(mgr, monkeypatch):
    _initialized(mgr)
    monkeypatch.setattr(pgm.subprocess, "run", FakePg(mgr, ctl_status=4))
    with pytest.raises(PgCommandError, match="exit code 4"):
        mgr.status()


# ── readiness / passwords ─────────────────────────────────────────────────────────

def test_is_ready_false_while_the_server_is_starting_and_true_after(mgr, monkeypatch):
    _initialized(mgr)
    states = [psycopg2.OperationalError("the database system is starting up"), SimpleNamespace(close=lambda: None)]

    def fake_connect(**kw):
        s = states.pop(0)
        if isinstance(s, Exception):
            raise s
        return s

    monkeypatch.setattr(pgm.psycopg2, "connect", fake_connect)
    assert mgr.is_ready() is False and mgr.is_ready() is True


def test_a_wrong_stored_password_is_a_clear_error_not_an_endless_wait(mgr, monkeypatch):
    _initialized(mgr)
    monkeypatch.setattr(pgm.psycopg2, "connect",
                        lambda **kw: (_ for _ in ()).throw(psycopg2.OperationalError('FATAL:  password authentication failed for user "medverse_admin"')))
    with pytest.raises(PgPasswordError, match="pg_admin.key does not match"):
        mgr.is_ready()


def test_missing_admin_key_for_an_existing_cluster_is_an_error_not_a_new_password(mgr):
    mgr.s.pgdata.mkdir(parents=True)
    (mgr.s.pgdata / "PG_VERSION").write_text("16\n")
    with pytest.raises(PgPasswordError, match="restore the config folder"):
        mgr.admin_password()
    assert not mgr.s.admin_key_file.exists()


def test_a_damaged_admin_key_is_an_error(mgr):
    mgr.s.admin_key_file.write_text("tiny")
    with pytest.raises(PgPasswordError, match="does not hold a valid"):
        mgr.admin_password()


def test_client_env_carries_the_password_only_in_the_environment(mgr):
    mgr.s.app_key_file.write_text(PW + "\n")
    env = mgr.client_env("app", "medverse_x")
    assert env["PGPASSWORD"] == PW and env["PGUSER"] == "medverse" and env["PGDATABASE"] == "medverse_x"
    assert env["PGHOST"] == "127.0.0.1" and env["PGPORT"] == "54329"


def test_command_errors_scrub_known_passwords(mgr, monkeypatch):
    mgr.s.app_key_file.write_text(PW + "\n")
    mgr.app_password()
    monkeypatch.setattr(pgm.subprocess, "run", lambda *a, **k: _cp(1, "", f"connection failed, password={PW}"))
    with pytest.raises(PgCommandError) as e:
        mgr._run([mgr.exe("pg_dump")])
    assert PW not in str(e.value) and "***" in str(e.value)


# ── provisioning with a fake connection ───────────────────────────────────────────

class FakeConn:
    def __init__(self, role_exists, db_exists):
        self.statements, self.role_exists, self.db_exists = [], role_exists, db_exists
        self.autocommit, self._last = False, None

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, q, params=None):
        text = q if isinstance(q, str) else repr(q)
        self.statements.append(text)
        self._last = text

    def fetchone(self):
        if "pg_roles" in self._last:
            return (1,) if self.role_exists else None
        if "pg_database" in self._last:
            return (1,) if self.db_exists else None
        return None

    def close(self):
        pass


def _prov(mgr, monkeypatch, role_exists, db_exists):
    conn = FakeConn(role_exists, db_exists)
    monkeypatch.setattr(mgr, "connect", lambda *a, **k: conn)
    mgr.s.admin_key_file.write_text(PW + "\n")
    return conn


def test_provision_creates_role_and_database_and_a_random_app_password(mgr, monkeypatch):
    conn = _prov(mgr, monkeypatch, False, False)
    assert mgr.provision() is True
    joined = "\n".join(conn.statements)
    assert "CREATE ROLE" in joined and "CREATE DATABASE" in joined and "NOSUPERUSER" in joined
    assert len(mgr.s.app_key_file.read_text().strip()) == 64
    # the password must not be logged by the server if a statement fails
    assert conn.statements[0].startswith("SET log_statement") and "log_min_error_statement" in conn.statements[1]
    assert conn.statements.index(next(s for s in conn.statements if "CREATE ROLE" in s)) > 1


def test_provision_is_a_no_op_when_everything_exists(mgr, monkeypatch):
    mgr.s.app_key_file.write_text(PW + "\n")
    conn = _prov(mgr, monkeypatch, True, True)
    assert mgr.provision() is False
    assert not any("CREATE" in s or "ALTER" in s for s in conn.statements)


def test_a_lost_app_key_is_repaired_by_resetting_the_role_password(mgr, monkeypatch):
    conn = _prov(mgr, monkeypatch, True, True)
    assert not mgr.s.app_key_file.exists()
    assert mgr.provision() is True
    assert any("ALTER ROLE" in s for s in conn.statements) and mgr.s.app_key_file.exists()


def test_the_live_database_cannot_be_dropped_through_the_manager(mgr):
    with pytest.raises(PgError, match="live database"):
        mgr.drop_database("medverse")
    with pytest.raises(PgError):
        mgr.drop_database("medverse; drop database x")


# ── S4c: crash recovery after a power cut is progress, not a failure ──────────────────────────────────────────────────────────

class _Clock:
    def __init__(self): self.t = 0.0
    def monotonic(self): return self.t
    def sleep(self, s): self.t += s


def _connect_script(monkeypatch, script):
    """script: list of (message or None) per attempt; None = connected. The last entry repeats."""
    seq = list(script)

    def fake_connect(**kw):
        m = seq.pop(0) if len(seq) > 1 else seq[0]
        if m is None:
            return SimpleNamespace(close=lambda: None)
        raise psycopg2.OperationalError(m)
    monkeypatch.setattr(pgm.psycopg2, "connect", fake_connect)


def test_wait_keeps_going_while_postgresql_says_it_is_starting_up(mgr, monkeypatch):
    _initialized(mgr)
    clock = _Clock()
    monkeypatch.setattr(pgm.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(pgm.time, "sleep", clock.sleep)
    _connect_script(monkeypatch, ["FATAL:  the database system is starting up"] * 400 + [None])        # about 100 s of replay at 0.25 s per try
    mgr.wait_until_ready(timeout=20)
    assert clock.t > 60


def test_recovery_has_a_hard_cap_and_a_clear_message(mgr, monkeypatch):
    _initialized(mgr)
    clock = _Clock()
    monkeypatch.setattr(pgm.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(pgm.time, "sleep", clock.sleep)
    _connect_script(monkeypatch, ["FATAL:  the database system is starting up"])
    with pytest.raises(PgStartError, match="did not accept connections within 9"):
        mgr.wait_until_ready(timeout=20)


def test_a_server_that_does_not_answer_at_all_still_times_out_at_the_normal_limit(mgr, monkeypatch):
    _initialized(mgr)
    clock = _Clock()
    monkeypatch.setattr(pgm.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(pgm.time, "sleep", clock.sleep)
    _connect_script(monkeypatch, ["connection refused"])
    with pytest.raises(PgStartError, match="within 20 seconds"):
        mgr.wait_until_ready(timeout=20)
    assert clock.t < 25


def test_start_keeps_waiting_when_pg_ctl_gives_up_but_the_server_is_recovering(mgr, fake, monkeypatch):
    _initialized(mgr)
    monkeypatch.setattr(pgm, "port_in_use", lambda h, p: False)
    waited = []
    monkeypatch.setattr(mgr, "wait_until_ready", lambda timeout=30.0, interval=0.25: waited.append(timeout))
    answers = iter([SimpleNamespace(running=False, ready=False, pid=None), SimpleNamespace(running=True, ready=False, pid=1)])   # before pg_ctl / after it gave up
    monkeypatch.setattr(mgr, "status", lambda: next(answers))
    fake.ctl_start_rc = 1
    assert mgr.start() is True and waited == [60.0]


# ── _run must never wait for a daemon that inherited the output handles (the `pg_ctl start` hang) ──────────────────

_SPAWN_DAEMON = ("import subprocess, sys; "
                 "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']); "
                 "print(p.pid, flush=True)")


def _kill_quietly(pid: int) -> None:
    import signal
    try:
        os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except OSError:
        pass


def test_run_returns_when_the_program_exits_even_if_a_daemon_it_started_keeps_running(mgr):
    """Stand-in for `pg_ctl start`: the program exits at once but leaves a long-lived child that inherited stdout / stderr.
    With pipes this blocked until the timeout (and for ever on Windows); with files it returns immediately."""
    import sys
    import time
    t0 = time.monotonic()
    proc = mgr._run([sys.executable, "-c", _SPAWN_DAEMON], timeout=60)
    elapsed = time.monotonic() - t0
    pid = int(proc.stdout.split()[0])
    try:
        assert proc.returncode == 0
        assert elapsed < 20, f"_run waited {elapsed:.0f}s for a daemon instead of returning when the program exited"
    finally:
        _kill_quietly(pid)


def test_run_timeout_is_a_prompt_error_with_the_output_so_far(mgr):
    import sys
    import time
    code = "import time; print('still working', flush=True); time.sleep(120)"
    t0 = time.monotonic()
    with pytest.raises(pgm.PgCommandError, match="did not finish within 3 seconds.*still working"):
        mgr._run([sys.executable, "-c", code], timeout=3)
    assert time.monotonic() - t0 < 30


def test_run_collects_stdout_and_stderr_separately(mgr):
    import sys
    proc = mgr._run([sys.executable, "-c", "import sys; print('to-out'); print('to-err', file=sys.stderr); sys.exit(3)"], check=False)
    assert (proc.returncode, proc.stdout.strip(), proc.stderr.strip()) == (3, "to-out", "to-err")


def test_invalid_pid_is_quarantined_only_when_no_postmaster_can_be_alive(mgr, fake, monkeypatch):
    _initialized(mgr)
    mgr.s.pid_file.write_text("")
    fake.ctl_status = 1
    monkeypatch.setattr(pgm, "port_in_use", lambda *a: False)
    monkeypatch.setattr(pgm, "_no_postgres_processes", lambda: False)
    with pytest.raises(PgCommandError):
        mgr.status()
    assert mgr.s.pid_file.exists()
    monkeypatch.setattr(pgm, "_no_postgres_processes", lambda: True)
    assert not mgr.status().running
    assert not mgr.s.pid_file.exists()
    assert len(list(mgr.s.pgdata.glob("postmaster.pid.damaged-*"))) == 1


def test_database_startup_wait_honors_service_stop(mgr, monkeypatch):
    mgr.cancel_requested = lambda: True
    monkeypatch.setattr(mgr, "is_ready", lambda: pytest.fail("stop must be checked first"))
    with pytest.raises(PgStartError, match="cancelled"):
        mgr.wait_until_ready()
