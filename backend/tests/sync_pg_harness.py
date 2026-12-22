"""A scratch PostgreSQL for the real-database tests. Same pattern as backend/tests/test_sync_migration_real.py (progress lines, lock timeout, a whole-run
deadline, clean shutdown) but written for this project: nothing is imported from backend/.

* needs SYNC_TEST_PG_BIN = a PostgreSQL bin folder (the one with initdb, pg_ctl); PostgreSQL REFUSES to run as root, so the tests skip as root;
* its own data folder under a scratch directory, listening on 127.0.0.1 on a random port (never 5432, never the port of a real server), trust auth, fsync off
  (speed; a scratch cluster only);
* every connection gets lock_timeout and statement_timeout, so a blocked statement FAILS with a message instead of hanging;
* a watchdog stops the whole server when the deadline passes, so a hang becomes an error; atexit and `stop()` kill the postmaster if pg_ctl cannot.
"""
from __future__ import annotations

import atexit
import os
import random
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

FORBIDDEN_PORTS = {5432, 54329}
LOCK_TIMEOUT_MS = 60_000
STATEMENT_TIMEOUT_MS = 300_000


def say(msg: str) -> None:
    print(f"[sync-pg {time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def pg_bin() -> str:
    return os.environ.get("SYNC_TEST_PG_BIN", "").strip()


def can_run() -> tuple[bool, str]:
    if not pg_bin():
        return False, "set SYNC_TEST_PG_BIN to a PostgreSQL bin folder to run the real-server tests"
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        return False, "PostgreSQL refuses to run as root"
    return True, ""


def _free_port() -> int:
    for _ in range(200):
        port = random.randint(20000, 45000)
        if port in FORBIDDEN_PORTS:
            continue
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("no free port found")


class ScratchPg:
    def __init__(self, workdir: Path, deadline_s: float = 1800.0):
        self.bin = Path(pg_bin())
        self.dir = Path(workdir) / "pgdata"
        self.sockdir = Path(workdir) / "sock"
        self.log = Path(workdir) / "postgres.log"
        self.port = _free_port()
        self.deadline_s = deadline_s
        self.started = False
        self._timer: threading.Timer | None = None
        self.expired = False

    def _run(self, argv: list[str], timeout: float = 120) -> None:
        out = self.dir.parent / f"{Path(argv[0]).name}.out"
        with open(out, "wb") as fh:                              # output goes to a FILE, never a pipe a child could keep open (the Windows hang)
            r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"{Path(argv[0]).name} failed ({r.returncode}): {out.read_text(errors='replace')[-600:]}")

    def start(self) -> "ScratchPg":
        assert self.port not in FORBIDDEN_PORTS
        self.sockdir.mkdir(parents=True, exist_ok=True)
        say(f"initdb in {self.dir}")
        self._run([str(self.bin / "initdb"), "-D", str(self.dir), "-A", "trust", "-U", "sync_admin", "-E", "UTF8", "--no-sync"])
        socket_option = "unix_socket_directories=" if os.name == "nt" else f'unix_socket_directories="{self.sockdir}"'
        opts = f"-p {self.port} -c listen_addresses=127.0.0.1 -c {socket_option} -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=120 -c shared_buffers=256MB"
        self._opts = opts
        say(f"starting on port {self.port}")
        self._run([str(self.bin / "pg_ctl"), "-D", str(self.dir), "-l", str(self.log), "-o", opts, "-w", "-t", "60", "start"], timeout=90)
        self.started = True
        atexit.register(self.stop)
        self._timer = threading.Timer(self.deadline_s, self._deadline)
        self._timer.daemon = True
        self._timer.start()
        say("ready")
        return self

    def start_again(self) -> None:
        """S5f: the postmaster was killed with SIGKILL (a crashed PostgreSQL). Start the SAME cluster again: PostgreSQL runs its own crash recovery from the WAL. Process kill only (the OS
        and its page cache survive), not a power cut: the scratch cluster runs with fsync=off by design."""
        assert self.started and self._opts
        self._run([str(self.bin / "pg_ctl"), "-D", str(self.dir), "-l", str(self.log), "-o", self._opts, "-w", "-t", "60", "start"], timeout=90)

    def _deadline(self) -> None:
        self.expired = True
        say(f"DEADLINE of {self.deadline_s:.0f}s passed: stopping the scratch server so blocked statements fail instead of hanging")
        self.stop()

    def url(self, dbname: str) -> str:
        return f"postgresql+psycopg2://sync_admin@127.0.0.1:{self.port}/{dbname}"

    def admin(self, sql: str, dbname: str = "postgres") -> None:
        import psycopg2
        conn = psycopg2.connect(host="127.0.0.1", port=self.port, user="sync_admin", dbname=dbname, connect_timeout=10)
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                cur.execute(sql)
        finally:
            conn.close()

    def pid(self) -> int | None:
        try:
            return int((self.dir / "postmaster.pid").read_text().splitlines()[0])
        except (OSError, ValueError, IndexError):
            return None

    def stop(self) -> bool:
        if not self.started:
            return True
        if self._timer:
            self._timer.cancel()
        try:
            subprocess.run([str(self.bin / "pg_ctl"), "-D", str(self.dir), "-m", "immediate", "-w", "-t", "30", "stop"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        except Exception:
            pass
        pid = self.pid()
        if pid:
            try:
                os.kill(pid, signal.SIGKILL)               # only the postmaster of THIS scratch folder
            except Exception:
                pass
        self.started = False
        say("stopped")
        return not (self.dir / "postmaster.pid").exists() or self.pid() is None


# Isolated protocol/crash tests use their own non-managed scratch clusters.
# The installed product uses desktop.BackupService instead of this test adapter.
from datetime import datetime, timezone
from app.sync.onboarding import OnboardingError, _sha

class PgBackup:
    """pg_dump -Fc / pg_restore --clean --if-exists. `url` is a postgresql:// URL (never logged). The desktop product passes the app's own BackupService instead (backup_fn)."""

    def __init__(self, url: str, pg_bin: str, folder: Path):
        import re
        self.url, self.bin, self.folder = re.sub(r"^postgresql\+\w+://", "postgresql://", str(url)), pg_bin, Path(folder)      # libpq wants the plain scheme

    def _connection(self):
        from sqlalchemy.engine import make_url
        url = make_url(self.url)
        env = dict(os.environ, PGPASSWORD=url.password or "")
        return ["--dbname", url.set(password=None).render_as_string(hide_password=False)], env

    def backup(self, label: str = "prejoin") -> dict:
        self.folder.mkdir(parents=True, exist_ok=True)
        dest = self.folder / f"{label}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}.dump"
        args, env = self._connection()
        r = subprocess.run([os.path.join(self.bin, "pg_dump"), "-Fc", "-f", str(dest), *args], env=env, capture_output=True, text=True, timeout=3600)
        if r.returncode != 0:
            raise OnboardingError("pg_dump failed: " + r.stderr.strip()[-300:])
        lst = subprocess.run([os.path.join(self.bin, "pg_restore"), "-l", str(dest)], capture_output=True, text=True, timeout=600)
        if lst.returncode != 0 or "TABLE DATA" not in lst.stdout:
            raise OnboardingError("The backup could not be listed back (pg_restore -l failed).")
        return {"path": str(dest), "sha256": _sha(dest), "bytes": dest.stat().st_size, "kind": "pg"}

    def restore(self, info: dict) -> None:
        if _sha(Path(info["path"])) != info["sha256"]:
            raise OnboardingError("The backup file changed since it was taken; refusing to restore it.")
        args, env = self._connection()
        r = subprocess.run([os.path.join(self.bin, "pg_restore"), "--clean", "--if-exists", "--no-owner", *args, info["path"]], env=env, capture_output=True, text=True, timeout=3600)
        if r.returncode not in (0, 1):                 # 1 = warnings only (e.g. a missing object to drop)
            raise OnboardingError("pg_restore failed: " + r.stderr.strip()[-300:])
