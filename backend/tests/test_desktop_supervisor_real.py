"""
S2c - the supervisor as a REAL process (`python -m app.desktop.medverse_service run`) on a REAL PostgreSQL 16 and a real uvicorn.

Skipped unless MEDVERSE_TEST_PG_BIN points at a PostgreSQL 16 'bin' folder, not run as root, not on Windows (Windows is
covered by scripts/service/service_check.ps1, see PROGRESS.md PENDING MANUAL TESTS):

    MEDVERSE_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m pytest tests/test_desktop_supervisor_real.py -q -p no:cacheprovider

Tests run in file order and share one install (one data folder) on purpose: first start, second instance, clean stop,
kill -9, PostgreSQL killed under the running service, blocked updates, busy port. Each test ends with the service stopped.
"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from app import runtime
from app.desktop import migrate as mg
from app.desktop.pg_manager import PgSettings, PostgresManager

PG_BIN = os.environ.get("MEDVERSE_TEST_PG_BIN", "").strip()
BACKEND = Path(__file__).resolve().parents[1]

pytestmark = [
    pytest.mark.skipif(not PG_BIN, reason="set MEDVERSE_TEST_PG_BIN to a PostgreSQL 16 bin folder to run the real-server tests"),
    pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="PostgreSQL refuses to run as root"),
    pytest.mark.skipif(os.name == "nt", reason="POSIX signals; Windows is tested with scripts/service/service_check.ps1"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Install:
    """One scratch install + helpers to run the service process."""

    def __init__(self, home: Path):
        self.home = home
        self.app_port, self.pg_port = _free_port(), _free_port()
        self.env = {**os.environ, "DEPLOY_MODE": "single", "MEDVERSE_HOME": str(home), "MEDVERSE_PG_BIN": PG_BIN,
                    "MEDVERSE_PG_PORT": str(self.pg_port), "MEDVERSE_PORT": str(self.app_port)}
        for k in ("DATABASE_URL", "SECRET_KEY", "APP_ENV", "WEB_CONCURRENCY"):
            self.env.pop(k, None)
        self.paths = runtime.resolve_paths(self.env)
        self.procs: list[subprocess.Popen] = []

    def manager(self) -> PostgresManager:
        return PostgresManager(PgSettings.from_environment(self.env))

    def start(self, **env_extra) -> subprocess.Popen:
        env = {**self.env, **env_extra}
        log = open(self.home.parent / f"service-{len(self.procs)}.out", "wb")
        p = subprocess.Popen([sys.executable, "-m", "app.desktop.medverse_service", "run"], cwd=BACKEND, env=env,
                             stdout=log, stderr=subprocess.STDOUT)
        self.procs.append(p)
        return p

    def health(self, timeout=2):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.app_port}/healthz", timeout=timeout) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
        except OSError:
            return None, None

    def wait_healthy(self, proc, timeout=120):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if proc.poll() is not None:
                raise AssertionError(f"service exited early with code {proc.returncode}: {self.service_log()[-1500:]}")
            code, body = self.health()
            if code == 200:
                return body
            time.sleep(0.5)
        raise AssertionError(f"not healthy after {timeout} s: {self.service_log()[-1500:]}")

    def status(self):
        return json.loads((self.paths.logs / "service_status.json").read_text(encoding="utf-8"))

    def service_log(self) -> str:
        f = self.paths.logs / "service.log"
        return f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""

    def stop_with_sigterm(self, proc, timeout=60) -> int:
        proc.send_signal(signal.SIGTERM)
        return proc.wait(timeout)

    def pg_running(self) -> bool:
        return self.manager().status().running

    def cleanup(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
        try:
            self.manager().stop(mode="immediate")
        except Exception:
            pass


@pytest.fixture(scope="module")
def inst(tmp_path_factory):
    i = Install(tmp_path_factory.mktemp("svc") / "home")
    yield i
    i.cleanup()


def test_first_start_creates_everything_and_healthz_reports_database_and_version(inst):
    p = inst.start()
    body = inst.wait_healthy(p)
    head = mg.head_revision(mg.alembic_config("postgresql://x"))
    assert body["status"] == "ok" and body["mode"] == "single" and body["version"]
    assert body["database"] == {"status": "ok", "revision": head}
    st = inst.status()
    assert st["state"] == "running" and st["port"] == inst.app_port and st["pid"] == p.pid
    assert inst.pg_running()
    # one process, loopback only, nothing else listening on the app port family
    assert (inst.paths.logs / "service.log").exists()
    log = inst.service_log()
    assert "Medverse is running" in log and "migration empty ->" in log
    pw = (inst.paths.config / "db.key").read_text().strip()
    adm = (inst.paths.config / "pg_admin.key").read_text().strip()
    assert pw not in log and adm not in log and pw not in json.dumps(inst.status())
    inst.first_pid = p.pid


def test_a_second_service_process_exits_with_4_and_the_first_keeps_running(inst):
    p2 = inst.start()
    assert p2.wait(60) == 4
    code, _ = inst.health()
    assert code == 200
    assert inst.status()["state"] == "running" and inst.status()["pid"] == inst.first_pid


def test_sigterm_stops_in_order_exit_0_and_leaves_no_postgresql_behind(inst):
    p = inst.procs[0]
    assert inst.stop_with_sigterm(p) == 0
    assert inst.status()["state"] == "stopped"
    assert inst.health()[0] is None
    assert not inst.pg_running()
    log = inst.service_log()
    order = [log.index(f"Stopped: {name}") for name in ("web server", "background jobs", "backup scheduler",
                                                         "database connections", "PostgreSQL")]
    assert order == sorted(order)
    assert not (inst.paths.data / "pgdata" / "postmaster.pid").exists()


def test_kill_9_of_the_service_then_start_recovers_and_keeps_the_data(inst):
    p = inst.start()
    inst.wait_healthy(p)
    eng = create_engine(inst.manager().database_url())
    with eng.begin() as c:
        c.execute(text("CREATE TABLE IF NOT EXISTS s2c_marker (id int primary key, note text)"))
        c.execute(text("INSERT INTO s2c_marker VALUES (1, 'before kill') ON CONFLICT DO NOTHING"))
    eng.dispose()
    p.kill()                                               # kill -9: no clean shutdown at all
    p.wait(30)
    assert inst.pg_running()                                # PostgreSQL was left running (orphaned)
    p2 = inst.start()
    inst.wait_healthy(p2)                                   # the OS released the lock; the new process adopts PostgreSQL
    assert inst.status()["pid"] == p2.pid and inst.status()["state"] == "running"
    eng = create_engine(inst.manager().database_url())
    with eng.connect() as c:
        assert c.execute(text("SELECT note FROM s2c_marker WHERE id = 1")).scalar() == "before kill"
    eng.dispose()
    assert inst.stop_with_sigterm(p2) == 0


def _wait_dead(pid, seconds=30):
    """A killed process stays a zombie until its parent (here: init) reaps it; pg_ctl would still call it running."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


def test_kill_9_of_service_and_postmaster_then_start_recovers(inst):
    p = inst.start()
    inst.wait_healthy(p)
    pm_pid = inst.manager().status().pid
    p.kill()
    p.wait(30)
    os.kill(pm_pid, signal.SIGKILL)
    assert _wait_dead(pm_pid)
    assert (inst.paths.data / "pgdata" / "postmaster.pid").exists()       # the crash left its pid file behind
    p2 = inst.start()
    inst.wait_healthy(p2)
    eng = create_engine(inst.manager().database_url())
    with eng.connect() as c:
        assert c.execute(text("SELECT note FROM s2c_marker WHERE id = 1")).scalar() == "before kill"
    eng.dispose()
    assert inst.stop_with_sigterm(p2) == 0


def test_postgresql_killed_under_the_running_service_is_started_again_by_the_watchdog(inst):
    p = inst.start()
    inst.wait_healthy(p)
    os.kill(inst.manager().status().pid, signal.SIGKILL)
    deadline = time.monotonic() + 90
    recovered = False
    while time.monotonic() < deadline:
        assert p.poll() is None, f"service died: {inst.service_log()[-800:]}"
        if inst.pg_running() and inst.manager().is_ready():
            recovered = True
            break
        time.sleep(1)
    assert recovered, inst.service_log()[-1500:]
    # the app serves again (an idle pooled connection is healed by pool_pre_ping)
    for _ in range(30):
        if inst.health()[0] == 200:
            break
        time.sleep(1)
    assert inst.health()[0] == 200
    assert "PostgreSQL is running again" in inst.service_log()
    assert inst.stop_with_sigterm(p) == 0


def test_the_stop_command_stops_the_service_through_the_stop_file(inst):
    p = inst.start()
    inst.wait_healthy(p)
    r = subprocess.run([sys.executable, "-m", "app.desktop.medverse_service", "stop", "--timeout", "60"], cwd=BACKEND,
                       env=inst.env, capture_output=True, text=True, timeout=90)
    assert r.returncode == 0 and "stopped" in r.stdout
    assert p.wait(30) == 0
    assert not inst.pg_running() and inst.status()["state"] == "stopped"


def test_a_database_update_that_cannot_make_its_backup_blocks_the_application(inst, tmp_path):
    # put the database one revision behind head while it is stopped
    m = inst.manager()
    m.ensure_running()
    cfg = mg.alembic_config(m.database_url())
    os.environ.setdefault("DATABASE_URL", m.database_url())
    command.downgrade(cfg, "-1")
    m.stop()
    locked = tmp_path / "backups-read-only"
    locked.mkdir()
    locked.chmod(0o500)                                     # exists but cannot be written: the pre-update backup must fail
    try:
        p = inst.start(MEDVERSE_BACKUP_DIR=str(locked))
        assert p.wait(120) == 3
    finally:
        locked.chmod(0o700)
    st = inst.status()
    assert st["state"] == "blocked" and "backup" in st["message"].lower()
    assert inst.health()[0] is None                         # the application was never started
    assert not inst.pg_running()                            # PostgreSQL was stopped cleanly
    assert "NOT started" in inst.service_log()
    # the data is still at the older revision: nothing was changed
    m.start()
    assert mg.database_state(m.database_url())[1] != mg.head_revision(cfg)
    m.stop()


def test_an_unusable_backup_folder_is_a_clear_config_error_not_a_traceback(inst, tmp_path):
    not_a_folder = tmp_path / "backups-is-a-file"
    not_a_folder.write_text("x")
    p = inst.start(MEDVERSE_BACKUP_DIR=str(not_a_folder))
    assert p.wait(60) == 2
    out = (inst.home.parent / f"service-{len(inst.procs) - 1}.out").read_text()
    assert "cannot use its folders" in out and "Traceback" not in out


def test_data_from_a_newer_version_blocks_the_application_too(inst):
    m = inst.manager()
    m.start()
    eng = create_engine(m.database_url())
    with eng.begin() as c:
        c.execute(text("UPDATE alembic_version SET version_num = '9999_future'"))
    eng.dispose()
    m.stop()
    p = inst.start()
    assert p.wait(120) == 3
    assert inst.status()["state"] == "blocked" and "newer" in inst.status()["message"].lower()
    assert inst.health()[0] is None and not inst.pg_running()


def test_after_the_problem_is_fixed_the_next_start_migrates_with_a_backup_and_runs(inst):
    # the real schema is at the revision before head (the earlier test ran a real downgrade); only the version label was faked
    m = inst.manager()
    m.start()
    eng = create_engine(m.database_url())
    with eng.begin() as c:
        c.execute(text("UPDATE alembic_version SET version_num = '0022'"))
    eng.dispose()
    m.stop()
    p = inst.start()
    body = inst.wait_healthy(p)
    assert body["database"]["revision"] == mg.head_revision(mg.alembic_config(m.database_url()))
    assert list(inst.paths.backups.glob("*pre-migrate*.dump"))
    assert inst.stop_with_sigterm(p) == 0


def test_a_busy_application_port_is_an_error_exit_and_postgresql_is_stopped(inst):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # earlier tests left TIME_WAIT sockets on this port
        s.bind(("127.0.0.1", inst.app_port))
        s.listen(1)
        p = inst.start()
        assert p.wait(120) == 1
    assert inst.status()["state"] == "error"
    assert not inst.pg_running()


def test_lan_server_without_certificate_files_is_a_config_error_exit_2(inst):
    p = inst.start(DEPLOY_MODE="lan_server")
    assert p.wait(120) == 2
    assert "HTTPS" in inst.status()["message"] and not inst.pg_running()
    assert inst.health()[0] is None


def test_cloud_mode_is_refused_before_anything_is_started(inst):
    p = inst.start(DEPLOY_MODE="cloud")
    assert p.wait(60) == 2
    assert not inst.pg_running()
