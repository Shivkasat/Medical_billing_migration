"""
The Medverse service supervisor (local-first step S2c): ONE process that runs the whole product on a desktop install.

    start-up   lock (one supervisor per PC) -> PostgreSQL (initdb / start / role) -> migrate to head (backup first)
               -> uvicorn (ONE worker, bind per mode as in app/serve.py) -> background jobs (reminders only, no website
               build) -> BackupScheduler -> status "running"
    watching   uvicorn thread alive? PostgreSQL answering? If PostgreSQL died it is started again; if that keeps failing
               (or uvicorn dies) the supervisor stops everything and exits with an error so the Windows service recovery
               restarts the whole thing.
    shutdown   (Ctrl+C, SIGTERM, Windows Ctrl+Break, or a stop-request file from `medverse_service stop`)
               uvicorn, then background jobs, then the backup scheduler, then PostgreSQL fast stop, then the lock.

A database update that fails (MigrationFailed / DatabaseNewerThanProgram) NEVER starts the application: exit code 3,
status "blocked", PostgreSQL is stopped cleanly. Exit codes: 0 clean stop, 1 error (the service manager may restart),
2 configuration error, 3 database update failed / data from a newer version (restarting will not help), 4 another
supervisor is already running.

Nothing here runs at import time. The slow, side-effect-full parts (building the PostgreSQL manager, starting uvicorn,
importing app.config) sit in small methods so the unit tests replace them with fakes. app.config / app.main are
imported only AFTER the database exists, because in a desktop mode app.config builds DATABASE_URL from config\\db.key.
Never imports or logs a password: errors from pg_manager are already scrubbed.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from app import runtime
from app.desktop.migrate import DatabaseNewerThanProgram, MigrationFailed
from app.desktop.pg_manager import PgError, PgSettings, PostgresManager
from app.desktop.svc_files import (LOCK_FILE_NAME, STATUS_FILE_NAME, STOP_FILE_NAME, InstanceLock, StatusFile,  # noqa: F401  (re-exported)
                                   request_stop, run_dir, status_path, stop_request_path)
from app.version import app_version

log = logging.getLogger("medverse.service")

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONFIG = 2
EXIT_DB_BLOCKED = 3
EXIT_ALREADY_RUNNING = 4

LOG_FILE_NAME = "service.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUPS = 10

PG_CHECK_EVERY_SECONDS = 15.0
PG_MAX_RESTART_FAILURES = 3
UVICORN_STOP_TIMEOUT = 30.0
WORKER_STOP_TIMEOUT = 15.0
SCHEDULER_STOP_TIMEOUT = 30.0
STARTUP_TIMEOUT = 90.0


def setup_logging(paths: runtime.Paths, *, console: bool = False, level: int = logging.INFO) -> Path:
    """Rotating log <logs>\\service.log (5 MB x 11 files). Replaces any handler of an earlier call. Returns the file path."""
    paths.logs.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_medverse", False):
            root.removeHandler(h)
            h.close()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    target = paths.logs / LOG_FILE_NAME
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(target, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")]
    if console:
        handlers.append(logging.StreamHandler(sys.stderr))
    for h in handlers:
        h.setFormatter(fmt)
        h._medverse = True            # type: ignore[attr-defined]
        root.addHandler(h)
    root.setLevel(level)
    return target


def install_signal_handlers(stop: threading.Event) -> list[str]:
    """Ctrl+C / SIGTERM (and SIGBREAK, what Windows sends a console process on Ctrl+Break or service stop) set `stop`.
    Only possible in the main thread; elsewhere it silently does nothing. Returns the names installed."""
    names = ["SIGINT", "SIGTERM"] + (["SIGBREAK"] if hasattr(signal, "SIGBREAK") else [])
    done = []
    for name in names:
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, lambda *_: stop.set())
            done.append(name)
        except (ValueError, OSError):
            pass
    return done


# ── the supervisor ──────────────────────────────────────────────────────────────

@dataclass
class ServerHandle:
    """What the supervisor needs from a running uvicorn (the real one wraps uvicorn.Server + a thread)."""
    is_alive: Callable[[], bool]
    is_started: Callable[[], bool]
    stop: Callable[[float], None]
    error: Callable[[], Optional[str]] = lambda: None
    reload_tls: Optional[Callable[[], None]] = None


@dataclass
class Supervisor:
    mode: str
    paths: runtime.Paths
    pg_bin: Optional[str] = None
    stop_event: threading.Event = field(default_factory=threading.Event)
    poll_seconds: float = 1.0
    pg_check_seconds: float = PG_CHECK_EVERY_SECONDS

    def __post_init__(self):
        self.status = StatusFile(status_path(self.paths), self.mode)
        self.lock = InstanceLock(run_dir(self.paths) / LOCK_FILE_NAME)
        self.manager: Optional[PostgresManager] = None
        self.scheduler = None
        self.discovery = None
        self.server: Optional[ServerHandle] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._worker_stop = threading.Event()
        self._started_at = time.time()
        self.exit_reason: Optional[str] = None
        self._next_tls_check = 0.0

    # ---- pieces the tests replace -------------------------------------------------------

    def make_manager(self) -> PostgresManager:
        settings = PgSettings.from_environment(paths=self.paths, bin_dir=self.pg_bin)
        manager = PostgresManager(settings)
        manager.cancel_requested = lambda: self.stop_event.is_set() or self._stop_requested()
        return manager

    def prepare_database(self):
        from app.desktop.backup import BackupService
        from app.desktop.migrate import prepare_database
        return prepare_database(self.manager, BackupService(self.manager))

    def build_server(self) -> ServerHandle:
        """Import the app (needs the database, see module doc) and prepare ONE uvicorn server in a thread."""
        from app import serve                      # imports app.config: only now, after db.key exists
        kwargs = serve.build_uvicorn_kwargs(self.mode)
        self.status.port = kwargs["port"]
        import uvicorn

        kwargs.pop("workers", None)
        access_log = (os.environ.get("MEDVERSE_ACCESS_LOG") or "").strip().lower() in ("1", "true", "yes")
        config = uvicorn.Config(log_config=None, access_log=access_log, lifespan="on", **kwargs)
        config.load()                              # import app.main here, in the main thread: errors are raised, not lost
        server = uvicorn.Server(config)
        failure: list[str] = []

        def target():
            try:
                server.run()
            except BaseException as exc:           # uvicorn calls sys.exit(1) when the port cannot be bound
                failure.append(f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__)
                log.error("uvicorn stopped with %s", failure[-1])

        thread = threading.Thread(target=target, name="medverse-uvicorn", daemon=True)
        thread.start()

        def stop(timeout: float) -> None:
            server.should_exit = True
            thread.join(timeout)
            if thread.is_alive():
                log.warning("uvicorn did not stop within %.0f s; forcing it", timeout)
                server.force_exit = True
                thread.join(5)

        return ServerHandle(is_alive=thread.is_alive, is_started=lambda: bool(server.started), stop=stop,
                            error=lambda: failure[0] if failure else None,
                            reload_tls=(lambda: config.ssl.load_cert_chain(kwargs["ssl_certfile"], kwargs["ssl_keyfile"])) if self.mode == runtime.LAN_SERVER else None)

    def start_background_jobs(self) -> None:
        from app import worker
        self._worker_stop.clear()
        self._worker_thread = threading.Thread(target=worker.run_loop, args=(self._worker_stop,),
                                               name="medverse-worker", daemon=True)
        self._worker_thread.start()

    def make_scheduler(self):
        from app.desktop.backup import BackupScheduler, BackupService
        return BackupScheduler(BackupService(self.manager))

    def dispose_engine(self) -> None:
        from app.database import engine
        engine.dispose()

    # ---- the sequence ---------------------------------------------------------------------

    def run(self) -> int:
        try:
            return self._run()
        except KeyboardInterrupt:
            self.stop_event.set()
            self._shutdown("stopped")
            return EXIT_OK
        except Exception:
            log.exception("The service supervisor failed")
            self.status.write("error", "The service failed unexpectedly. See service.log.")
            self._shutdown("error")
            return EXIT_ERROR
        finally:
            self.lock.release()

    def _run(self) -> int:
        if self.mode == runtime.CLOUD or not runtime.is_desktop(self.mode):
            log.error("The service supports desktop modes only (got %r).", self.mode)
            self.status.write("error", "DEPLOY_MODE must be single, lan_server or sync for the service.")
            return EXIT_CONFIG
        try:
            runtime.require_backend_mode(self.mode)
        except RuntimeError as exc:
            log.error("%s", exc)
            self.status.write("error", str(exc))
            return EXIT_CONFIG
        acquired = False
        for _ in range(10):
            if self.lock.acquire():
                acquired = True
                break
            time.sleep(0.02)
        if not acquired:
            log.error("Another Medverse service process is already running; this one exits.")
            return EXIT_ALREADY_RUNNING
        self._discard_old_stop_request()
        log.info("Medverse service %s starting, mode=%s, pid=%s", app_version(), self.mode, os.getpid())
        self.status.write("starting", "Starting the database.")
        try:
            self.manager = self.make_manager()
        except PgError as exc:
            log.error("PostgreSQL is not usable: %s", exc)
            self.status.write("error", str(exc))
            return EXIT_CONFIG

        # 1. PostgreSQL + migration. A failed update must never start the application.
        try:
            self.status.write("starting", "Starting the database and checking for updates.")
            ensured, result = self.prepare_database()
            log.info("Database ready on 127.0.0.1:%s; migration %s -> %s (migrated now: %s)", ensured.port,
                     result.from_revision or "empty", result.to_revision, result.migrated)
        except (MigrationFailed, DatabaseNewerThanProgram) as exc:
            log.error("DATABASE UPDATE FAILED, the application is NOT started: %s", exc)
            self.status.write("blocked", str(exc))
            self._stop_database()
            return EXIT_DB_BLOCKED
        except PgError as exc:
            if self.stop_event.is_set() or self._stop_requested():
                self._shutdown("stopped")
                return EXIT_OK
            log.error("The database could not be started: %s", exc)
            self.status.write("error", str(exc))
            self._stop_database()
            return EXIT_ERROR

        if self.stop_event.is_set() or self._stop_requested():
            self._shutdown("stopped")
            return EXIT_OK

        # 2. the application
        try:
            self.status.write("starting", "Starting the application.")
            self.server = self.build_server()
        except RuntimeError as exc:        # bad MEDVERSE_PORT, lan_server without certificate, WEB_CONCURRENCY > 1, bad config
            log.error("The application cannot start: %s", exc)
            self.status.write("error", str(exc))
            self._shutdown("error")
            return EXIT_CONFIG
        if not self._wait_started():
            self._shutdown("error")
            return EXIT_ERROR
        from app import serve
        self.discovery = serve._start_discovery(self.mode)
        self.start_background_jobs()
        self.scheduler = self.make_scheduler()
        self.scheduler.start()
        self.status.write("running", "Medverse is running.")
        log.info("Medverse is running (port %s).", self.status.port)

        # 3. watch
        code = self._watch()
        self._shutdown("stopped" if code == EXIT_OK else "error")
        return code

    def _wait_started(self) -> bool:
        deadline = time.monotonic() + STARTUP_TIMEOUT
        while time.monotonic() < deadline:
            if self.server.is_started():
                return True
            if not self.server.is_alive():
                reason = self.server.error() or "the web server stopped while starting"
                log.error("The web server did not start: %s", reason)
                self.status.write("error", f"The web server did not start: {reason}")
                return False
            if self.stop_event.is_set():
                return True
            time.sleep(0.1)
        log.error("The web server did not become ready within %.0f s", STARTUP_TIMEOUT)
        self.status.write("error", "The web server did not start in time.")
        return False

    def _maintain_tls(self) -> None:
        if (self.mode != runtime.LAN_SERVER or self.server is None or self.server.reload_tls is None
                or os.environ.get("MEDVERSE_TLS_CERT") or os.environ.get("MEDVERSE_TLS_KEY")):
            return
        now = time.monotonic()
        if now < self._next_tls_check:
            return
        self._next_tls_check = now + 60
        from app.desktop import lan_cert
        try:
            result = lan_cert.ensure_lan_tls(self.paths.tls)
            if result.server_issued or result.ca_created:
                self.server.reload_tls()
                log.info("LAN TLS certificate reloaded after address/expiry change")
        except (OSError, RuntimeError, ValueError):
            log.exception("LAN certificate renewal needs attention; existing TLS context retained")

    def _watch(self) -> int:
        failures = 0
        next_pg_check = time.monotonic() + self.pg_check_seconds
        while not self.stop_event.wait(self.poll_seconds):
            if self._stop_requested():
                log.info("Stop requested through the stop file.")
                return EXIT_OK
            self._maintain_tls()
            if not self.server.is_alive():
                log.error("The web server stopped by itself (%s).", self.server.error() or "no reason given")
                self.status.write("error", "The web server stopped unexpectedly; the service will restart.")
                return EXIT_ERROR
            if time.monotonic() >= next_pg_check:
                next_pg_check = time.monotonic() + self.pg_check_seconds
                try:
                    if self.manager.is_ready():
                        failures = 0
                        continue
                    log.warning("PostgreSQL is not answering; trying to start it again.")
                    self.manager.start()
                    failures = 0
                    log.info("PostgreSQL is running again.")
                except Exception as exc:
                    failures += 1
                    log.error("PostgreSQL restart attempt %d of %d failed: %s", failures, PG_MAX_RESTART_FAILURES, exc)
                    if failures >= PG_MAX_RESTART_FAILURES:
                        self.status.write("error", "The database stopped and could not be restarted.")
                        return EXIT_ERROR
        log.info("Stop signal received.")
        return EXIT_OK

    # ---- stopping ---------------------------------------------------------------------------

    def _discard_old_stop_request(self) -> None:
        p = stop_request_path(self.paths)
        try:
            if p.exists() and p.stat().st_mtime < self._started_at:
                p.unlink()
        except OSError:
            pass

    def _stop_requested(self) -> bool:
        try:
            return stop_request_path(self.paths).stat().st_mtime >= self._started_at
        except OSError:
            return False

    def _stop_database(self) -> None:
        if self.manager is None:
            return
        try:
            if self.manager.stop(mode="fast"):
                log.info("PostgreSQL stopped (fast).")
        except Exception as exc:
            log.error("PostgreSQL did not stop cleanly: %s", exc)

    def _shutdown(self, final_state: str) -> None:
        """uvicorn -> background jobs -> backup scheduler -> PostgreSQL fast stop. Every step is tried even if one fails."""
        if final_state == "stopped":
            self.status.write("stopping", "Stopping.")   # for "error" the message explaining WHY was written already: keep it
        steps: list[tuple[str, Callable[[], None]]] = []
        if self.discovery is not None:
            steps.append(("LAN discovery", self.discovery.stop))
        if self.server is not None:
            steps.append(("web server", lambda: self.server.stop(60.0 if self.mode == runtime.SYNC else UVICORN_STOP_TIMEOUT)))
        if self._worker_thread is not None:
            def stop_worker():
                self._worker_stop.set()
                self._worker_thread.join(WORKER_STOP_TIMEOUT)
            steps.append(("background jobs", stop_worker))
        if self.scheduler is not None:
            steps.append(("backup scheduler", lambda: self.scheduler.stop(SCHEDULER_STOP_TIMEOUT)))
        if self.server is not None:
            steps.append(("database connections", self.dispose_engine))
        steps.append(("PostgreSQL", self._stop_database))
        for name, fn in steps:
            try:
                fn()
                log.info("Stopped: %s", name)
            except Exception:
                log.exception("Could not stop %s cleanly", name)
        self.server = self._worker_thread = self.scheduler = self.discovery = None
        if final_state == "stopped":
            self.status.write("stopped", "Medverse is stopped.")
        # state "error" / "blocked" was written already with its message; keep it
        log.info("Medverse service stopped.")
