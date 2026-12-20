"""
Embedded PostgreSQL 16 lifecycle for a DESKTOP install (local-first step S2b, ADR D1).

What this module does (given a folder holding the PostgreSQL 16 binaries; it never bundles or downloads them):
  * initdb on the first run, into <data dir>\\pgdata. initdb writes into a scratch folder first and the folder is renamed
    only when initdb finished, so a power cut half way never leaves a half-initialised "pgdata".
  * listens on 127.0.0.1 ONLY, on a dedicated port (default 54329, env MEDVERSE_PG_PORT), scram-sha-256 passwords.
  * two roles: a bootstrap superuser (password file pg_admin.key) used only to create/rename/drop databases, and the
    application role "medverse" (password file db.key) that owns the database and is what the backend connects as.
    Both passwords are random, live in files under the config dir (like secret.key) and are passed to child programs
    through the PGPASSWORD environment variable, never on a command line, never in a log line.
  * start / stop / restart / status / readiness wait, port-in-use detection, stale postmaster.pid handling.

Not done here (other steps): the Windows service wrapper (S2c), bundling PostgreSQL in the installer (S3c), the service
account and its ACLs (installer + acl.py), LAN access (S4a: PostgreSQL stays on localhost in every mode).
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence
from urllib.parse import quote

import psycopg2
from psycopg2 import sql

from app import runtime

log = logging.getLogger("medverse.pg")

HOST = "127.0.0.1"
DEFAULT_PORT = 54329
APP_ROLE = "medverse"
APP_DB = "medverse"
ADMIN_ROLE = "medverse_admin"
REQUIRED_MAJOR = 16

ADMIN_KEY_FILE_NAME = "pg_admin.key"
APP_KEY_FILE_NAME = "db.key"
_MIN_PASSWORD_LEN = 32
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # no console flash when a Windows service starts a child
_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


# ── errors ───────────────────────────────────────────────────────────────────

class PgError(RuntimeError):
    """Base class: every message is written for a person reading a log, and never contains a password."""


class PgBinariesError(PgError):
    pass


class PgNotInitializedError(PgError):
    pass


class PgPasswordError(PgError):
    pass


class PgPortInUseError(PgError):
    pass


class PgStartError(PgError):
    pass


class PgCommandError(PgError):
    def __init__(self, message: str, returncode: int | None = None):
        super().__init__(message)
        self.returncode = returncode


# ── settings ─────────────────────────────────────────────────────────────────

def _exe(name: str) -> str:
    return name + (".exe" if os.name == "nt" else "")


@dataclass(frozen=True)
class PgSettings:
    bin_dir: Path
    paths: runtime.Paths
    port: int = DEFAULT_PORT
    host: str = HOST
    app_role: str = APP_ROLE
    app_db: str = APP_DB
    admin_role: str = ADMIN_ROLE

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None, paths: runtime.Paths | None = None,
                         bin_dir: Path | str | None = None) -> "PgSettings":
        env = os.environ if environ is None else environ
        paths = paths or runtime.resolve_paths(env)
        raw_bin = bin_dir or (env.get("MEDVERSE_PG_BIN") or "").strip()
        if not raw_bin:
            raise PgBinariesError(
                "The folder with the PostgreSQL 16 programs is not set. Pass --pg-bin <folder> or set MEDVERSE_PG_BIN "
                "(the folder that contains initdb and pg_ctl, usually <PostgreSQL>\\bin)."
            )
        return cls(bin_dir=Path(raw_bin), paths=paths, port=parse_port(env.get("MEDVERSE_PG_PORT")))

    @property
    def pgdata(self) -> Path:
        return self.paths.data / "pgdata"

    @property
    def pgdata_scratch(self) -> Path:
        return self.paths.data / "pgdata.initializing"

    @property
    def pid_file(self) -> Path:
        return self.pgdata / "postmaster.pid"

    @property
    def admin_key_file(self) -> Path:
        return self.paths.config / ADMIN_KEY_FILE_NAME

    @property
    def app_key_file(self) -> Path:
        return self.paths.config / APP_KEY_FILE_NAME

    @property
    def start_log(self) -> Path:
        return self.paths.logs / "postgres-start.log"

    @property
    def server_log_dir(self) -> Path:
        return self.paths.logs / "postgres"


def parse_port(raw: str | None) -> int:
    value = (raw or "").strip()
    if not value:
        return DEFAULT_PORT
    try:
        port = int(value)
    except ValueError:
        raise PgError(f"MEDVERSE_PG_PORT={value!r} is not a number.") from None
    if not 1024 <= port <= 65535:
        raise PgError(f"MEDVERSE_PG_PORT={port} is outside 1024-65535.")
    return port


def check_identifier(name: str) -> str:
    """Database names we create or drop are lower-case letters, digits and underscores only (no quoting tricks)."""
    if not _IDENT_RE.match(name or ""):
        raise PgError(f"{name!r} is not an allowed database name (lower-case letters, digits, underscore; max 63).")
    return name


# ── secret files ─────────────────────────────────────────────────────────────

def _write_new_secret(path: Path) -> str:
    """Publish a complete new password without replacing an existing file; mode 0600 on POSIX."""
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_hex(32)
    from app.atomic_files import create_private_file
    create_private_file(path, (key + "\n").encode("utf-8"))
    return key


def _read_secret(path: Path, label: str) -> str:
    value = path.read_text(encoding="utf-8").strip()
    if len(value) < _MIN_PASSWORD_LEN:
        raise PgPasswordError(
            f"{path} exists but does not hold a valid {label} (need at least {_MIN_PASSWORD_LEN} characters). "
            "It was not replaced automatically. Restore the config folder from a backup."
        )
    return value


def read_database_url(paths: runtime.Paths | None = None, environ: Mapping[str, str] | None = None) -> str | None:
    """DATABASE_URL of the managed database, or None when this PC has no managed database yet (no db.key file).

    Used by config.py in desktop modes when DATABASE_URL is not set explicitly. Read-only: it never creates anything.
    """
    env = os.environ if environ is None else environ
    paths = paths or runtime.resolve_paths(env)
    key_file = paths.config / APP_KEY_FILE_NAME
    if not key_file.is_file():
        return None
    password = _read_secret(key_file, "database password")
    return build_url(APP_ROLE, password, HOST, parse_port(env.get("MEDVERSE_PG_PORT")), APP_DB)


def build_url(role: str, password: str, host: str, port: int, dbname: str) -> str:
    return f"postgresql://{quote(role, safe='')}:{quote(password, safe='')}@{host}:{port}/{quote(dbname, safe='')}"


def redact_url(url: str) -> str:
    return re.sub(r"(://[^:/@]+:)[^@]*@", r"\1***@", url)


# ── port / pid helpers ───────────────────────────────────────────────────────

def port_in_use(host: str, port: int) -> bool:
    """True when something already listens on host:port.

    A connection attempt is the real test. The extra bind test (POSIX only, with SO_REUSEADDR) catches a listener that
    refuses us; without SO_REUSEADDR it would wrongly fail for ~1 minute after a restart because of TIME_WAIT sockets of
    the connections the old server had. On Windows SO_REUSEADDR lets a second socket share a busy port, so no bind test.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1.0)
        if probe.connect_ex((host, port)) == 0:
            return True
    if os.name == "nt":
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as binder:
        binder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            binder.bind((host, port))
        except OSError:
            return True
    return False


def _no_postgres_processes() -> bool:
    """Conservative crash recovery: an ambiguous/other postmaster prevents cleanup."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        class Entry(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                        ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        api.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        api.Process32FirstW.argtypes = api.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = api.CreateToolhelp32Snapshot(2, 0)
        if handle == ctypes.c_void_p(-1).value:
            return False
        try:
            entry = Entry(); entry.dwSize = ctypes.sizeof(entry)
            if not api.Process32FirstW(handle, ctypes.byref(entry)):
                return False
            while True:
                if entry.szExeFile.lower() in ("postgres.exe", "postmaster.exe"):
                    return False
                if not api.Process32NextW(handle, ctypes.byref(entry)):
                    return ctypes.get_last_error() == 18  # ERROR_NO_MORE_FILES
        finally:
            api.CloseHandle(handle)
    else:
        processes = Path("/proc")
        if not processes.is_dir():
            return False
        try:
            for process in processes.iterdir():
                if process.name.isdigit():
                    try:
                        if (process / "comm").read_text().strip() in ("postgres", "postmaster"):
                            return False
                    except FileNotFoundError:
                        continue
            return True
        except OSError:
            return False


def read_pid_file_pid(pid_file: Path) -> int | None:
    try:
        first = pid_file.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        return int(first)
    except (OSError, IndexError, ValueError):
        return None


@dataclass(frozen=True)
class PgStatus:
    running: bool            # pg_ctl says a postmaster is alive for this data directory
    pid: int | None
    ready: bool              # a login as the bootstrap role succeeded just now


@dataclass(frozen=True)
class EnsureResult:
    initialized_now: bool
    started_now: bool
    provisioned_now: bool
    port: int
    database_url_redacted: str


# ── the manager ──────────────────────────────────────────────────────────────

class PostgresManager:
    def __init__(self, settings: PgSettings):
        self.s = settings
        self._secrets: set[str] = set()
        self.cancel_requested = lambda: False

    # -- running programs ------------------------------------------------------

    def exe(self, name: str) -> str:
        return str(self.s.bin_dir / _exe(name))

    def check_binaries(self) -> None:
        missing = [n for n in ("initdb", "pg_ctl", "postgres", "pg_dump", "pg_restore") if not (self.s.bin_dir / _exe(n)).is_file()]
        if missing:
            raise PgBinariesError(
                f"PostgreSQL programs not found in {self.s.bin_dir}: {', '.join(_exe(n) for n in missing)}. "
                "Point MEDVERSE_PG_BIN at the PostgreSQL 16 'bin' folder."
            )

    def binary_major(self) -> int:
        self.check_binaries()
        out = self._run([self.exe("postgres"), "--version"]).stdout
        m = re.search(r"\(PostgreSQL\)\s+(\d+)", out)
        if not m:
            raise PgBinariesError(f"Could not read the PostgreSQL version from: {out.strip()[:120]!r}")
        major = int(m.group(1))
        if major != REQUIRED_MAJOR:
            raise PgBinariesError(f"PostgreSQL {REQUIRED_MAJOR} is required, but {self.s.bin_dir} holds version {major}.")
        return major

    def _scrub(self, text: str) -> str:
        for secret in self._secrets:
            if secret:
                text = text.replace(secret, "***")
        return text

    def client_env(self, role: str = "app", dbname: str | None = None) -> dict[str, str]:
        """Environment for pg_dump / pg_restore / psql: password in PGPASSWORD (never in argv)."""
        if role == "admin":
            user, password = self.s.admin_role, self.admin_password()
        else:
            user, password = self.s.app_role, self.app_password()
        return {"PGHOST": self.s.host, "PGPORT": str(self.s.port), "PGUSER": user, "PGPASSWORD": password,
                "PGDATABASE": dbname or self.s.app_db, "PGCONNECT_TIMEOUT": "10"}

    def _run(self, argv: Sequence[str], *, env_extra: Mapping[str, str] | None = None, timeout: float = 300,
             check: bool = True) -> subprocess.CompletedProcess:
        """Run a PostgreSQL program and collect its output.

        Output goes to temporary FILES, never to pipes. `pg_ctl start` leaves the server running as a grandchild that inherits
        the handles of pg_ctl; with a pipe the reader waits for an end-of-file that only comes when the SERVER exits, so the call
        blocked until `timeout` and, on Windows, `subprocess.run` then waited on the pipe a second time with no limit at all (the
        test run that never finished). A file has no end-of-file to wait for: the call returns when the program itself exits.
        """
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}   # no stray PGPASSWORD / PGHOST
        env.update(env_extra or {})
        with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
            def _collected() -> tuple[str, str]:
                texts = []
                for fh in (out_f, err_f):
                    fh.flush()
                    fh.seek(0)
                    texts.append(fh.read().decode("utf-8", errors="replace"))
                return texts[0], texts[1]

            try:
                proc = subprocess.run(list(argv), env=env, stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f,
                                      timeout=timeout, creationflags=_NO_WINDOW)
            except subprocess.TimeoutExpired:
                tail = self._scrub("".join(_collected()).strip())[-500:]
                raise PgCommandError(f"{Path(argv[0]).name} did not finish within {int(timeout)} seconds."
                                     + (f" Its output so far: {tail}" if tail else "")) from None
            except OSError as exc:
                raise PgCommandError(f"Could not run {argv[0]}: {self._scrub(str(exc))}") from None
            if proc.stdout is None and proc.stderr is None:          # the real subprocess.run: output is in the files
                out, err = _collected()
                proc = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
        if check and proc.returncode != 0:
            tail = self._scrub((proc.stderr or proc.stdout or "").strip())[-1500:]
            raise PgCommandError(f"{Path(argv[0]).name} failed (exit code {proc.returncode}): {tail}", proc.returncode)
        return proc

    # -- passwords ---------------------------------------------------------------

    def admin_password(self) -> str:
        path = self.s.admin_key_file
        if not path.is_file():
            raise PgPasswordError(
                f"{path} is missing, so the local database cannot be opened. If this PC already has a database, restore "
                "the config folder from a backup; a new password cannot be set without it."
            )
        pw = _read_secret(path, "database admin password")
        self._secrets.add(pw)
        return pw

    def app_password(self) -> str:
        path = self.s.app_key_file
        if not path.is_file():
            raise PgPasswordError(f"{path} is missing; start the database once (`python -m app.desktop up`) to create it.")
        pw = _read_secret(path, "database password")
        self._secrets.add(pw)
        return pw

    def database_url(self) -> str:
        return build_url(self.s.app_role, self.app_password(), self.s.host, self.s.port, self.s.app_db)

    # -- connections ---------------------------------------------------------------

    def connect(self, dbname: str | None = None, *, role: str = "app", autocommit: bool = False, timeout: int = 5):
        if role == "admin":
            user, password = self.s.admin_role, self.admin_password()
            dbname = dbname or "postgres"
        else:
            user, password = self.s.app_role, self.app_password()
            dbname = dbname or self.s.app_db
        conn = psycopg2.connect(host=self.s.host, port=self.s.port, user=user, password=password, dbname=dbname,
                                connect_timeout=timeout)
        conn.autocommit = autocommit
        return conn

    # -- initialisation --------------------------------------------------------------

    def is_initialized(self) -> bool:
        return (self.s.pgdata / "PG_VERSION").is_file()

    def initialize(self) -> bool:
        """initdb on the first run. Returns True when a new cluster was created, False when one already existed."""
        major = self.binary_major()
        self.s.paths.ensure()
        if self.s.pgdata.exists():
            version_file = self.s.pgdata / "PG_VERSION"
            if not version_file.is_file():
                raise PgNotInitializedError(
                    f"{self.s.pgdata} exists but is not a PostgreSQL data folder (no PG_VERSION). It was not touched. "
                    "Move it away on purpose if it is not needed."
                )
            found = version_file.read_text(encoding="utf-8").strip().split(".")[0]
            if found != str(major):
                raise PgBinariesError(f"The data folder was made by PostgreSQL {found}, the programs are version {major}. "
                                      "Upgrading the database format is not supported here (it needs the update flow).")
            return False

        if self.s.pgdata_scratch.exists():
            log.warning("Removing the leftover scratch folder of an interrupted initdb: %s", self.s.pgdata_scratch)
            shutil.rmtree(self.s.pgdata_scratch)

        admin_key = self.s.admin_key_file
        password = _read_secret(admin_key, "database admin password") if admin_key.is_file() else _write_new_secret(admin_key)
        self._secrets.add(password)

        pwfile = self._write_temp_pwfile(password)
        try:
            self.s.server_log_dir.mkdir(parents=True, exist_ok=True)
            base = [self.exe("initdb"), "-D", str(self.s.pgdata_scratch), "-U", self.s.admin_role, "--auth=scram-sha-256",
                    f"--pwfile={pwfile}", "-E", "UTF8", "--no-instructions"]
            # ICU en-US collation: product / customer names sort like in the cloud database (case-insensitive first level).
            # A PostgreSQL built without ICU cannot do it; fall back to the C locale and say so in the log.
            conf = ["-c", f"listen_addresses={self.s.host}", "-c", f"port={self.s.port}", "-c", "unix_socket_directories=",
                    "-c", "fsync=on", "-c", "synchronous_commit=on", "-c", "full_page_writes=on",
                    "-c", "max_connections=60",
                    "-c", "logging_collector=on", "-c", f"log_directory={self.s.server_log_dir.as_posix()}",
                    "-c", "log_filename=postgresql-%a.log", "-c", "log_truncate_on_rotation=on",
                    "-c", "log_rotation_age=1d", "-c", "log_rotation_size=0"]
            icu = ["--locale=C", "--locale-provider=icu", "--icu-locale=en-US"]
            proc = self._run(base + icu + conf, check=False)
            if proc.returncode != 0 and "icu" in (proc.stderr or "").lower():
                log.warning("This PostgreSQL build has no ICU; creating the cluster with the C locale (names sort case-sensitively).")
                if self.s.pgdata_scratch.exists():
                    shutil.rmtree(self.s.pgdata_scratch)
                proc = self._run(base + ["--locale=C"] + conf, check=False)
            if proc.returncode != 0:
                if self.s.pgdata_scratch.exists():
                    shutil.rmtree(self.s.pgdata_scratch, ignore_errors=True)
                tail = self._scrub((proc.stderr or proc.stdout or "").strip())[-1500:]
                raise PgCommandError(f"initdb failed (exit code {proc.returncode}): {tail}", proc.returncode)
        finally:
            try:
                os.remove(pwfile)
            except OSError:
                pass
        self._rename_with_retry(self.s.pgdata_scratch, self.s.pgdata)
        log.info("Created a new PostgreSQL %s data folder at %s", major, self.s.pgdata)
        return True

    def _write_temp_pwfile(self, password: str) -> str:
        path = self.s.paths.config / f".initdb-{secrets.token_hex(4)}.pw"
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(password + "\n")
        return str(path)

    @staticmethod
    def _rename_with_retry(src: Path, dst: Path, attempts: int = 8) -> None:
        for i in range(attempts):
            try:
                os.replace(src, dst)
                return
            except OSError:
                if i == attempts - 1:
                    raise
                time.sleep(1.0)   # antivirus or an indexer can hold a freshly written file for a moment on Windows

    # -- start / stop --------------------------------------------------------------------

    def status(self) -> PgStatus:
        if not self.is_initialized():
            return PgStatus(False, None, False)
        proc = self._run([self.exe("pg_ctl"), "status", "-D", str(self.s.pgdata)], check=False)
        if proc.returncode == 0:
            return PgStatus(True, read_pid_file_pid(self.s.pid_file), self.is_ready())
        if proc.returncode == 3:
            return PgStatus(False, None, False)
        if (self.s.pid_file.exists() and read_pid_file_pid(self.s.pid_file) is None
                and not port_in_use(self.s.host, self.s.port) and _no_postgres_processes()):
            # Preserve evidence; never remove a PID while any postmaster may be alive.
            import uuid
            damaged = self.s.pid_file.with_name("postmaster.pid.damaged-" + uuid.uuid4().hex)
            self.s.pid_file.rename(damaged)
            log.warning("Quarantined an invalid postmaster.pid after confirming no PostgreSQL process is running")
            return PgStatus(False, None, False)
        raise PgCommandError(f"pg_ctl status gave exit code {proc.returncode}: {self._scrub((proc.stderr or proc.stdout or '').strip())[-500:]}",
                             proc.returncode)

    def is_ready(self) -> bool:
        try:
            self.connect("postgres", role="admin", timeout=2).close()
            return True
        except psycopg2.OperationalError as exc:
            if "password authentication failed" in str(exc):
                raise PgPasswordError("The database refused the stored admin password (pg_admin.key does not match this data folder).") from None
            # SQLSTATE 57P03: the server is up but still replaying its log after a crash / power cut. That is progress, not a failure (S4c drill D4).
            self._recovering = "starting up" in str(exc) or "recovery mode" in str(exc)
            return False

    RECOVERY_GRACE_SECONDS = 900.0

    def wait_until_ready(self, timeout: float = 30.0, interval: float = 0.25) -> None:
        """Wait for connections. `timeout` is for a server that is not answering at all; while PostgreSQL itself says it is still starting up
        (crash recovery after a power cut can take minutes on a slow disk) the wait continues up to RECOVERY_GRACE_SECONDS."""
        start = time.monotonic()
        deadline, hard = start + timeout, start + max(timeout, self.RECOVERY_GRACE_SECONDS)
        self._recovering = False
        while True:
            if self.cancel_requested():
                raise PgStartError("Database startup was cancelled by the service stop request.")
            if self.is_ready():
                return
            now = time.monotonic()
            if now >= deadline and not (self._recovering and now < hard):
                raise PgStartError(f"PostgreSQL did not accept connections within {int(now - start)} seconds.{self._log_hint()}")
            time.sleep(interval)

    def start(self, timeout: float = 60.0) -> bool:
        """Make sure the server is running. Returns True when this call started it, False when it already ran."""
        if not self.is_initialized():
            raise PgNotInitializedError("The local database has not been created yet (run initialize / `python -m app.desktop up`).")
        self.binary_major()
        st = self.status()
        if st.running:
            if st.ready:
                return False
            self.wait_until_ready(timeout=20)      # a postmaster that is still starting (or recovering, which extends the wait); never delete its pid file
            return False
        if self.s.pid_file.exists():
            old = read_pid_file_pid(self.s.pid_file)
            log.warning("Removing a stale postmaster.pid (process %s is not running)", old)
            try:
                self.s.pid_file.unlink()
            except OSError as exc:
                raise PgStartError(f"Could not remove the stale {self.s.pid_file}: {exc}") from None
        if port_in_use(self.s.host, self.s.port):
            raise PgPortInUseError(
                f"Port {self.s.port} on {self.s.host} is already used by another program, so the Medverse database cannot start. "
                "Close the other program, or set a different MEDVERSE_PG_PORT (in medverse.env) and try again."
            )
        self.s.paths.logs.mkdir(parents=True, exist_ok=True)
        self._trim_start_log()
        opts = f"-c listen_addresses={self.s.host} -p {self.s.port} -c unix_socket_directories= -c fsync=on -c synchronous_commit=on -c full_page_writes=on"
        proc = self._run([self.exe("pg_ctl"), "start", "-D", str(self.s.pgdata), "-l", str(self.s.start_log), "-W",
                          "-t", str(int(timeout)), "-o", opts], timeout=timeout + 30, check=False)
        if proc.returncode != 0:
            # pg_ctl -w gives up after `timeout` seconds although the server it started keeps going (crash recovery): if the postmaster is alive,
            # keep waiting for it instead of reporting a failure and leaving a half-recovered server behind.
            if self.status().running:
                log.warning("pg_ctl stopped waiting, but PostgreSQL is running (recovering?); waiting for it")
                self.wait_until_ready(timeout=timeout)
                return True
            tail = self._scrub((proc.stderr or proc.stdout or "").strip())[-800:]
            raise PgStartError(f"PostgreSQL did not start (pg_ctl exit code {proc.returncode}): {tail}{self._log_hint()}")
        self.wait_until_ready(timeout=timeout)
        return True

    def stop(self, mode: str = "fast", timeout: float = 60.0) -> bool:
        """Stop the server. Returns True when this call stopped it, False when it was not running."""
        if mode not in ("smart", "fast", "immediate"):
            raise PgError(f"Unknown stop mode {mode!r}")
        if not self.is_initialized():
            return False
        st = self.status()
        if not st.running:
            return False
        proc = self._run([self.exe("pg_ctl"), "stop", "-D", str(self.s.pgdata), "-m", mode, "-w", "-t", str(int(timeout))],
                         timeout=timeout + 30, check=False)
        if proc.returncode != 0:
            raise PgCommandError(f"PostgreSQL did not stop (pg_ctl exit code {proc.returncode}): "
                                 f"{self._scrub((proc.stderr or proc.stdout or '').strip())[-500:]}", proc.returncode)
        return True

    def restart(self) -> None:
        self.stop()
        self.start()

    # -- provisioning (role + database) ------------------------------------------------------

    def provision(self) -> bool:
        """Create the application role and database when missing. Returns True when something was created or repaired."""
        changed = False
        key_file = self.s.app_key_file
        if key_file.is_file():
            app_pw = _read_secret(key_file, "database password")
        else:
            app_pw = _write_new_secret(key_file)
            changed = True                           # the role (if it exists) gets this new password below
        self._secrets.add(app_pw)
        conn = self.connect("postgres", role="admin", autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute("SET log_statement = 'none'")
                cur.execute("SET log_min_error_statement = 'panic'")       # a failing CREATE ROLE must not write the password to the log
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (self.s.app_role,))
                if cur.fetchone() is None:
                    cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                        sql.Identifier(self.s.app_role), sql.Literal(app_pw)))
                    changed = True
                elif changed:
                    cur.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(self.s.app_role), sql.Literal(app_pw)))
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (self.s.app_db,))
                if cur.fetchone() is None:
                    cur.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                        sql.Identifier(self.s.app_db), sql.Identifier(self.s.app_role)))
                    changed = True
        finally:
            conn.close()
        return changed

    def ensure_running(self) -> EnsureResult:
        """The one call a service makes at startup: initdb if needed, start, create role/database if needed."""
        created = self.initialize()
        started = self.start()
        provisioned = self.provision()
        return EnsureResult(created, started, provisioned, self.s.port, redact_url(self.database_url()))

    # -- databases ------------------------------------------------------------------------------

    def list_databases(self) -> list[str]:
        conn = self.connect("postgres", role="admin", autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' ORDER BY datname")
                return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def database_exists(self, name: str) -> bool:
        return name in self.list_databases()

    def database_size_bytes(self, name: str | None = None) -> int:
        conn = self.connect("postgres", role="admin", autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_database_size(%s)", (name or self.s.app_db,))
                return int(cur.fetchone()[0])
        finally:
            conn.close()

    def create_database(self, name: str) -> None:
        check_identifier(name)
        conn = self.connect("postgres", role="admin", autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                    sql.Identifier(name), sql.Identifier(self.s.app_role)))
        finally:
            conn.close()

    def drop_database(self, name: str) -> None:
        """Drop a database we created. The live database itself can never be dropped through this call."""
        check_identifier(name)
        if name == self.s.app_db:
            raise PgError("Refusing to drop the live database.")
        conn = self.connect("postgres", role="admin", autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()", (name,))
                cur.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name)))
        finally:
            conn.close()

    def swap_databases(self, new_live: str, old_name: str) -> None:
        """Rename live -> old_name and new_live -> live in ONE transaction (all or nothing). Other sessions are cut off first."""
        check_identifier(new_live)
        check_identifier(old_name)
        live = self.s.app_db
        conn = self.connect("postgres", role="admin", autocommit=True)
        try:
            with conn.cursor() as cur:
                for db in (live, new_live):
                    cur.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()", (db,))
                cur.execute("BEGIN")
                try:
                    cur.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(live), sql.Identifier(old_name)))
                    cur.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(new_live), sql.Identifier(live)))
                    cur.execute("COMMIT")
                except Exception:
                    cur.execute("ROLLBACK")
                    raise
        finally:
            conn.close()

    # -- helpers ------------------------------------------------------------------------------------

    def _trim_start_log(self) -> None:
        try:
            if self.s.start_log.exists() and self.s.start_log.stat().st_size > 1_000_000:
                os.replace(self.s.start_log, self.s.start_log.with_suffix(".old"))
        except OSError:
            pass

    def _log_hint(self) -> str:
        try:
            lines = self.s.start_log.read_text(encoding="utf-8", errors="replace").splitlines()[-6:]
        except OSError:
            return ""
        text = self._scrub(" | ".join(x.strip() for x in lines if x.strip()))
        return f" Last lines of {self.s.start_log}: {text}" if text else ""
