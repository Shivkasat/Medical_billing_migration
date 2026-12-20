"""
S2c - the service supervisor, with fakes (no PostgreSQL, no uvicorn, no threads that matter).

What is checked: the start-up order, that a failed database update never starts the application, the shutdown order
(uvicorn -> background jobs -> backup scheduler -> database connections -> PostgreSQL), that one failing stop step does not
skip the others, the PostgreSQL watchdog, the single-instance lock, the stop-request file, exit codes and the status file.
The same behaviour against a real PostgreSQL and a real uvicorn is in test_desktop_supervisor_real.py.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import threading
import time
from types import SimpleNamespace

import pytest

from app import runtime
from app.desktop import medverse_service as ms
from app.desktop import supervisor as sv
from app.desktop.migrate import DatabaseNewerThanProgram, MigrationFailed
from app.desktop.pg_manager import PgError, PgPortInUseError


@pytest.fixture()
def paths(tmp_path):
    p = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "home")})
    p.ensure()
    return p


class FakeManager:
    def __init__(self, events, ready=True):
        self.events, self.ready = events, ready
        self.start_calls = 0
        self.start_error: Exception | None = None
        self.stop_error: Exception | None = None

    def is_ready(self):
        return self.ready

    def start(self):
        self.start_calls += 1
        self.events.append("pg.start")
        if self.start_error:
            raise self.start_error
        self.ready = True
        return True

    def stop(self, mode="fast", timeout=60.0):
        self.events.append(f"pg.stop({mode})")
        if self.stop_error:
            raise self.stop_error
        return True


class FakeSupervisor(sv.Supervisor):
    """Replaces every method that touches PostgreSQL, uvicorn, threads of the real app."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.events: list[str] = []
        self.prepare_error: Exception | None = None
        self.server_error: Exception | None = None
        self.server_alive = True
        self.server_started = True
        self.fake_ready = True
        self.scheduler_stop_error: Exception | None = None
        self.on_running = None            # callback once "running" has been reached (lets a test stop the loop)

    def make_manager(self):
        self.fake_manager = FakeManager(self.events, ready=self.fake_ready)
        return self.fake_manager

    def prepare_database(self):
        self.events.append("prepare_database")
        if self.prepare_error:
            raise self.prepare_error
        return (SimpleNamespace(port=54329),
                SimpleNamespace(from_revision=None, to_revision="0023", migrated=True))

    def build_server(self):
        self.events.append("build_server")
        if self.server_error:
            raise self.server_error
        self.status.port = 8470

        def stop(timeout):
            self.events.append("server.stop")
            self.server_alive = False
        return sv.ServerHandle(is_alive=lambda: self.server_alive, is_started=lambda: self.server_started, stop=stop,
                               error=lambda: "boom" if not self.server_alive else None)

    def start_background_jobs(self):
        self.events.append("jobs.start")
        self._worker_thread = threading.Thread(target=lambda: self._worker_stop.wait(5), daemon=True)
        self._worker_thread.start()

    def make_scheduler(self):
        outer = self

        class Sched:
            def start(self):
                outer.events.append("scheduler.start")

            def stop(self, timeout):
                outer.events.append("scheduler.stop")
                if outer.scheduler_stop_error:
                    raise outer.scheduler_stop_error
        return Sched()

    def dispose_engine(self):
        self.events.append("engine.dispose")

    def _watch(self):
        if self.on_running:
            self.on_running(self)
        return super()._watch()


def make(paths, mode=runtime.SINGLE, **kw):
    s = FakeSupervisor(mode=mode, paths=paths, poll_seconds=0.01, pg_check_seconds=0.02, **kw)
    return s


def status_of(paths):
    return json.loads(sv.status_path(paths).read_text(encoding="utf-8"))


# ── order ───────────────────────────────────────────────────────────────────────

def test_startup_order_then_clean_shutdown_in_the_required_order(paths):
    s = make(paths)
    s.on_running = lambda sup: sup.stop_event.set()
    assert s.run() == sv.EXIT_OK
    assert s.events == ["prepare_database", "build_server", "jobs.start", "scheduler.start",
                        "server.stop", "scheduler.stop", "engine.dispose", "pg.stop(fast)"]
    st = status_of(paths)
    assert st["state"] == "stopped" and st["port"] == 8470 and st["mode"] == "single"


def test_the_worker_thread_is_stopped_after_uvicorn_and_before_the_scheduler(paths):
    s = make(paths)
    order = []
    s.on_running = lambda sup: sup.stop_event.set()
    orig_stop = s.make_scheduler

    def make_scheduler():
        sched = orig_stop()
        real = sched.stop
        sched.stop = lambda t: (order.append(("scheduler", s._worker_stop.is_set(), "server.stop" in s.events)), real(t))
        return sched
    s.make_scheduler = make_scheduler
    s.run()
    assert order == [("scheduler", True, True)]      # worker stop flag already set, uvicorn already stopped


def test_status_is_running_while_the_application_runs(paths):
    s = make(paths)
    seen = {}

    def cb(sup):
        seen.update(status_of(paths))
        sup.stop_event.set()
    s.on_running = cb
    s.run()
    assert seen["state"] == "running" and seen["port"] == 8470 and seen["pid"] == os.getpid()
    assert set(seen) >= {"state", "message", "pid", "version", "mode", "port", "updated_utc"}


def test_the_lock_is_released_at_the_end(paths):
    s = make(paths)
    s.on_running = lambda sup: sup.stop_event.set()
    s.run()
    other = sv.InstanceLock(sv.run_dir(paths) / sv.LOCK_FILE_NAME)
    assert other.acquire() is True
    other.release()


# ── database problems never start the application ───────────────────────────────

@pytest.mark.parametrize("error", [
    MigrationFailed("update failed", backup="/b.dump", from_revision="0022", now_revision="0022"),
    DatabaseNewerThanProgram("database is newer"),
])
def test_a_failed_database_update_blocks_the_application_and_stops_postgresql(paths, error):
    s = make(paths)
    s.prepare_error = error
    assert s.run() == sv.EXIT_DB_BLOCKED
    assert "build_server" not in s.events and "jobs.start" not in s.events and "scheduler.start" not in s.events
    assert s.events[-1] == "pg.stop(fast)"
    st = status_of(paths)
    assert st["state"] == "blocked" and str(error) in st["message"]


def test_postgresql_that_cannot_start_is_an_error_exit_not_a_blocked_one(paths):
    s = make(paths)
    s.prepare_error = PgPortInUseError("port 54329 is used by another program")
    assert s.run() == sv.EXIT_ERROR
    assert "build_server" not in s.events
    assert status_of(paths)["state"] == "error"


def test_an_unexpected_exception_is_logged_stops_everything_and_exits_1(paths, caplog):
    s = make(paths)
    s.prepare_error = ZeroDivisionError("bug")
    with caplog.at_level(logging.ERROR):
        assert s.run() == sv.EXIT_ERROR
    assert "build_server" not in s.events
    assert any("failed unexpectedly" in r.getMessage() or "supervisor failed" in r.getMessage() for r in caplog.records)
    assert status_of(paths)["state"] == "error"


def test_a_missing_postgresql_folder_is_a_config_error(paths):
    class S(FakeSupervisor):
        def make_manager(self):
            raise PgError("PostgreSQL programs not found in X")
    s = S(mode=runtime.SINGLE, paths=paths)
    assert s.run() == sv.EXIT_CONFIG
    assert "prepare_database" not in s.events


@pytest.mark.parametrize("mode", [runtime.CLOUD, runtime.LAN_CLIENT])
def test_modes_the_service_cannot_run_are_config_errors_and_start_nothing(paths, mode):
    s = make(paths, mode=mode)
    assert s.run() == sv.EXIT_CONFIG
    assert s.events == []
    assert status_of(paths)["state"] == "error"


def test_a_bad_application_config_exits_2_and_stops_postgresql(paths):
    s = make(paths)
    s.server_error = RuntimeError("DEPLOY_MODE=lan_server needs HTTPS")
    assert s.run() == sv.EXIT_CONFIG
    assert s.events[-1] == "pg.stop(fast)" and "jobs.start" not in s.events
    assert "HTTPS" in status_of(paths)["message"]


def test_a_web_server_that_dies_while_starting_is_an_error_and_stops_postgresql(paths):
    s = make(paths)
    s.server_started = False
    s.server_alive = False
    assert s.run() == sv.EXIT_ERROR
    assert "jobs.start" not in s.events and s.events[-1] == "pg.stop(fast)"
    assert "did not start" in status_of(paths)["message"]


# ── watching ────────────────────────────────────────────────────────────────────

def test_a_web_server_that_dies_later_ends_the_service_with_an_error_and_a_full_shutdown(paths):
    s = make(paths)
    s.on_running = lambda sup: setattr(sup, "server_alive", False)
    assert s.run() == sv.EXIT_ERROR
    assert s.events[-3:] == ["scheduler.stop", "engine.dispose", "pg.stop(fast)"]
    assert status_of(paths)["state"] == "error"


def test_the_watchdog_starts_postgresql_again_when_it_stops_answering(paths):
    s = make(paths)

    def cb(sup):
        sup.fake_manager.ready = False
        threading.Timer(0.3, sup.stop_event.set).start()
    s.on_running = cb
    assert s.run() == sv.EXIT_OK
    assert s.fake_manager.start_calls >= 1 and "pg.start" in s.events


def test_three_failed_postgresql_restarts_end_the_service_with_an_error(paths):
    s = make(paths)

    def cb(sup):
        sup.fake_manager.ready = False
        sup.fake_manager.start_error = PgError("cannot start")
    s.on_running = cb
    assert s.run() == sv.EXIT_ERROR
    assert s.fake_manager.start_calls == sv.PG_MAX_RESTART_FAILURES
    assert "could not be restarted" in status_of(paths)["message"]


def test_a_stop_request_file_stops_the_service_cleanly(paths):
    s = make(paths)
    s.on_running = lambda sup: sv.request_stop(paths)
    assert s.run() == sv.EXIT_OK
    assert s.events[-1] == "pg.stop(fast)"


def test_a_stop_request_that_is_older_than_this_process_is_ignored_and_removed(paths):
    old = sv.request_stop(paths)
    past = time.time() - 3600
    os.utime(old, (past, past))
    s = make(paths)
    s.on_running = lambda sup: threading.Timer(0.2, sup.stop_event.set).start()
    t0 = time.monotonic()
    assert s.run() == sv.EXIT_OK
    assert time.monotonic() - t0 >= 0.2           # it did NOT stop at once because of the old file
    assert not old.exists()


# ── shutdown ────────────────────────────────────────────────────────────────────

def test_one_failing_stop_step_does_not_skip_the_others(paths, caplog):
    s = make(paths)
    s.scheduler_stop_error = RuntimeError("scheduler stuck")
    s.on_running = lambda sup: sup.stop_event.set()
    with caplog.at_level(logging.ERROR):
        assert s.run() == sv.EXIT_OK
    assert s.events[-2:] == ["engine.dispose", "pg.stop(fast)"]
    assert any("scheduler" in r.getMessage() for r in caplog.records)


def test_a_postgresql_stop_error_is_logged_not_raised(paths):
    s = make(paths)
    s.on_running = lambda sup: (setattr(sup.fake_manager, "stop_error", PgError("stop failed")), sup.stop_event.set())
    assert s.run() == sv.EXIT_OK


def test_a_stop_signal_during_the_database_phase_still_stops_cleanly_without_starting_the_app(paths):
    s = make(paths)
    s.stop_event.set()
    assert s.run() == sv.EXIT_OK
    assert "build_server" not in s.events and s.events[-1] == "pg.stop(fast)"


# ── single instance ────────────────────────────────────────────────────────────

def test_a_second_supervisor_exits_with_4_and_touches_nothing(paths):
    first = sv.InstanceLock(sv.run_dir(paths) / sv.LOCK_FILE_NAME)
    assert first.acquire()
    try:
        s = make(paths)
        assert s.run() == sv.EXIT_ALREADY_RUNNING
        assert s.events == []
        assert first.is_held_by_someone() is True
        assert not sv.status_path(paths).exists()    # the running one's status is not overwritten
    finally:
        first.release()


def test_instance_lock_basics(paths):
    path = sv.run_dir(paths) / "x.lock"
    a, b = sv.InstanceLock(path), sv.InstanceLock(path)
    assert a.is_held_by_someone() is False
    assert a.acquire() is True and b.acquire() is False
    assert b.is_held_by_someone() is True
    a.release()
    assert b.acquire() is True
    b.release()


# ── logging, signals, files ──────────────────────────────────────────────────────

def test_setup_logging_writes_a_rotating_file_and_replaces_its_own_handlers(paths):
    root = logging.getLogger()
    before = [h for h in root.handlers if not getattr(h, "_medverse", False)]
    try:
        target = sv.setup_logging(paths)
        sv.setup_logging(paths)
        mine = [h for h in root.handlers if getattr(h, "_medverse", False)]
        assert len(mine) == 1
        handler = mine[0]
        assert isinstance(handler, logging.handlers.RotatingFileHandler)
        assert handler.maxBytes == 5 * 1024 * 1024 and handler.backupCount == 10
        logging.getLogger("medverse.service").info("hello-from-test")
        handler.flush()
        assert target == paths.logs / "service.log" and "hello-from-test" in target.read_text(encoding="utf-8")
    finally:
        for h in list(root.handlers):
            if getattr(h, "_medverse", False):
                root.removeHandler(h)
                h.close()
        assert [h for h in root.handlers if not getattr(h, "_medverse", False)] == before


def test_setup_logging_rotates_when_the_file_is_full(paths, monkeypatch):
    monkeypatch.setattr(sv, "LOG_MAX_BYTES", 2000)
    monkeypatch.setattr(sv, "LOG_BACKUPS", 2)
    root = logging.getLogger()
    try:
        target = sv.setup_logging(paths)
        lg = logging.getLogger("medverse.rotation-test")
        for i in range(200):
            lg.info("line %d %s", i, "x" * 50)
        for h in root.handlers:
            h.flush()
        assert (target.parent / "service.log.1").exists()
        assert not (target.parent / "service.log.3").exists()
    finally:
        for h in list(root.handlers):
            if getattr(h, "_medverse", False):
                root.removeHandler(h)
                h.close()


@pytest.mark.skipif(os.name == "nt", reason="uses os.kill with SIGTERM")
def test_sigterm_and_sigint_set_the_stop_event():
    ev = threading.Event()
    old = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        names = sv.install_signal_handlers(ev)
        assert "SIGINT" in names and "SIGTERM" in names
        os.kill(os.getpid(), signal.SIGTERM)
        assert ev.wait(2)
        ev.clear()
        os.kill(os.getpid(), signal.SIGINT)
        assert ev.wait(2)
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def test_signal_handlers_outside_the_main_thread_do_nothing_and_do_not_raise():
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("names", sv.install_signal_handlers(threading.Event())))
    t.start()
    t.join()
    assert out["names"] == []


def test_status_file_is_written_atomically_and_never_raises_on_a_bad_path(tmp_path):
    f = tmp_path / "blocker"
    f.write_text("x")
    StatusFile = sv.StatusFile
    StatusFile(f / "sub" / "status.json", "single").write("running", "m")      # parent is a file: must not raise
    ok = StatusFile(tmp_path / "s.json", "single")
    ok.write("running", "x" * 5000)
    doc = StatusFile.read(tmp_path / "s.json")
    assert doc["state"] == "running" and len(doc["message"]) == 1000
    assert not (tmp_path / "s.json.tmp").exists()
    assert StatusFile.read(tmp_path / "missing.json") is None


# ── the command line (medverse_service) ─────────────────────────────────────────

def test_cli_refuses_to_run_without_deploy_mode(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "unconfigured"))
    monkeypatch.delenv("DEPLOY_MODE", raising=False)
    with pytest.raises(SystemExit) as e:
        ms.main(["run"])
    assert e.value.code == sv.EXIT_CONFIG
    assert "DEPLOY_MODE is not set" in capsys.readouterr().err


def test_cli_refuses_cloud_and_a_bad_mode(monkeypatch, tmp_path):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("DEPLOY_MODE", "cloud")
    assert ms.main(["run"]) == sv.EXIT_CONFIG
    monkeypatch.setenv("DEPLOY_MODE", "nonsense")
    with pytest.raises(SystemExit) as e:
        ms.main(["run"])
    assert e.value.code == sv.EXIT_CONFIG
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_medverse", False):
            root.removeHandler(h)
            h.close()


def test_cli_stop_with_no_service_running_says_so(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "h"))
    monkeypatch.delenv("DEPLOY_MODE", raising=False)
    assert ms.main(["stop"]) == 0
    assert "not running" in capsys.readouterr().out


def test_cli_stop_writes_the_request_and_waits_for_the_lock_to_go(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "h"))
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "h")})
    lock = sv.InstanceLock(sv.run_dir(paths) / sv.LOCK_FILE_NAME)
    assert lock.acquire()
    threading.Timer(0.6, lambda: (sv.stop_request_path(paths).exists() and lock.release())).start()
    assert ms.main(["stop", "--timeout", "10"]) == 0
    assert "stopped" in capsys.readouterr().out
    assert sv.stop_request_path(paths).exists()


def test_cli_stop_times_out_when_the_process_will_not_go(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "h"))
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "h")})
    lock = sv.InstanceLock(sv.run_dir(paths) / sv.LOCK_FILE_NAME)
    assert lock.acquire()
    try:
        assert ms.main(["stop", "--timeout", "1"]) == 1
        assert "still running" in capsys.readouterr().err
    finally:
        lock.release()


def test_cli_status_reports_state_and_exit_code(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path / "h"))
    paths = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "h")})
    assert ms.main(["status"]) == 1                                  # no status file yet
    sv.StatusFile(sv.status_path(paths), "single").write("running", "ok")
    assert ms.main(["status"]) == 1                                  # file says running but no process holds the lock
    lock = sv.InstanceLock(sv.run_dir(paths) / sv.LOCK_FILE_NAME)
    assert lock.acquire()
    try:
        capsys.readouterr()
        assert ms.main(["status"]) == 0
        assert json.loads(capsys.readouterr().out)["process_running"] is True
    finally:
        lock.release()


# ── the real build_server wiring (uvicorn.Config) without starting anything ────────

def test_build_server_uses_one_worker_loopback_and_no_default_uvicorn_logging(monkeypatch, paths):
    import uvicorn
    from app import serve

    monkeypatch.setenv("DEPLOY_MODE", "single")
    captured = {}

    class FakeConfig:
        def __init__(self, **kw):
            captured.update(kw)

        def load(self):
            captured["loaded"] = True

    class FakeServer:
        started = False
        should_exit = False
        force_exit = False

        def __init__(self, config):
            pass

        def run(self):
            return None

    monkeypatch.setattr(uvicorn, "Config", FakeConfig)
    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    monkeypatch.setattr(serve, "build_uvicorn_kwargs", lambda mode, environ=None: {
        "app": "app.main:app", "host": "127.0.0.1", "port": 8470, "workers": 1, "proxy_headers": False, "server_header": False})
    s = sv.Supervisor(mode=runtime.SINGLE, paths=paths)
    handle = s.build_server()
    assert captured["host"] == "127.0.0.1" and captured["port"] == 8470
    assert "workers" not in captured and captured["log_config"] is None and captured["access_log"] is False
    assert captured["proxy_headers"] is False and captured["loaded"] is True
    assert s.status.port == 8470
    handle.stop(1)


def test_cli_run_with_an_unusable_folder_prints_a_plain_error_and_exits_2(monkeypatch, tmp_path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setenv("MEDVERSE_HOME", str(blocker / "home"))      # a folder cannot be created below a file
    monkeypatch.setenv("DEPLOY_MODE", "single")
    assert ms.main(["run"]) == sv.EXIT_CONFIG
    err = capsys.readouterr().err
    assert "cannot use its folders" in err and "Traceback" not in err


def test_worker_run_loop_stops_when_the_event_is_set_and_installs_no_signal_handlers(monkeypatch):
    from app import worker

    ev = threading.Event()
    ev.set()
    before = signal.getsignal(signal.SIGTERM)
    worker.run_loop(ev, once=False)                                  # returns at once: stop already set
    assert signal.getsignal(signal.SIGTERM) is before
