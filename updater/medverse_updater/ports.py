"""Everything the updater does to the machine goes through these small classes, so the whole flow is tested with fakes on Linux.
The Windows implementations (sc.exe, the service exe's `db` commands, the silent installer, loopback HTTP) are NOT run in the sandbox."""
from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable


class PortError(Exception):
    pass


class ScService:
    """The Windows service (WinSW registers it as `Medverse`). Used only for the rollback: the installer stops and starts it itself during a normal upgrade."""

    def __init__(self, name: str = "Medverse", run: Callable | None = None, sleep=time.sleep):
        self.name, self._run, self._sleep = name, run or subprocess.run, sleep

    def _sc(self, *args) -> str:
        r = self._run([str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "sc.exe") if os.name == "nt" else "sc.exe", *args], capture_output=True, text=True, timeout=60)
        return (r.stdout or "") + (r.stderr or "")

    def state(self) -> str:
        m = re.search(r"STATE\s*:\s*\d+\s+(\w+)", self._sc("query", self.name))
        return m.group(1).upper() if m else "UNKNOWN"

    def stop(self, timeout: float = 120.0) -> None:
        if self.state() == "STOPPED":
            return
        self._sc("stop", self.name)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.state() == "STOPPED":
                return
            self._sleep(2)
        raise PortError("the Medverse service did not stop in time")

    def start(self) -> None:
        self._sc("start", self.name)

    def close_launcher(self, app_dir: Path) -> None:
        if os.name != "nt":
            return
        exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        script = "Get-Process -Name medverse_launcher -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $env:MEDVERSE_LAUNCHER_PATH } | Stop-Process -Force -ErrorAction Stop"
        result = self._run([str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
                           env=dict(os.environ, MEDVERSE_LAUNCHER_PATH=str(app_dir / "medverse_launcher.exe")),
                           capture_output=True, text=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise PortError("Could not close the installed Medverse launcher for rollback.")


class ServiceExeBackup:
    """`medverse_service.exe db ...` (added in S6b: the compiled exe now exposes the database CLI)."""

    def __init__(self, service_exe: str, home: str, run: Callable | None = None):
        self.exe, self.home, self._run = service_exe, home, run or subprocess.run

    def _db(self, *args, timeout=1800):
        import os
        env = dict(os.environ, MEDVERSE_HOME=self.home)
        bundled_pg = Path(self.exe).resolve().parent.parent / "pgsql" / "bin"
        if not env.get("MEDVERSE_PG_BIN") and bundled_pg.is_dir():
            env["MEDVERSE_PG_BIN"] = str(bundled_pg)
        r = self._run([self.exe, "db", *args], capture_output=True, text=True, timeout=timeout, env=env)
        if r.returncode != 0:
            raise PortError(f"database command {args[0]} failed (exit {r.returncode}): {(r.stderr or r.stdout or '').strip()[:300]}")
        return r.stdout or ""

    def create(self) -> str:
        # The application service is stopped before the safety snapshot. Start only
        # PostgreSQL for pg_dump, then stop it so no application writes can resume.
        self._db("start")
        try:
            out = self._db("backup", "--reason", "manual")
        finally:
            self._db("stop")
        m = re.search(r"OK backup written: (.+?)(?: \(\d+ bytes|$)", out.strip().splitlines()[-1] if out.strip() else "")
        if not m:
            raise PortError("the backup command did not say where the backup is")
        return m.group(1).strip()

    def capacity_plan(self) -> dict:
        try:
            result = json.loads(self._db("space-plan", timeout=120).strip().splitlines()[-1])
            size = result["data_bytes"]
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise ValueError("invalid size")
            if not Path(result["data_dir"]).is_absolute() or not Path(result["backup_dir"]).is_absolute():
                raise ValueError("invalid storage paths")
            return result
        except (KeyError, ValueError, IndexError, TypeError):
            raise PortError("The database capacity plan was not valid. Use the full installer or ask support.") from None

    def verify(self, path: str) -> None:
        self._db("verify", path)

    def restore(self, path: str) -> None:
        """During a roll back the service (and with it PostgreSQL) is stopped, and `db restore` does not start PostgreSQL itself:
        start it, restore, and always stop it again so the service starts it the normal way afterwards."""
        self._db("start")
        try:
            self._db("restore", "--file", path, "--replace-live", "--yes")
        finally:
            try:
                self._db("stop")
            except PortError:
                pass


class SilentInstaller:
    ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPGRADE"]

    def __init__(self, run: Callable | None = None):
        self._run = run or subprocess.run

    def command(self, exe: str, log_path: str) -> list[str]:
        return [exe, *self.ARGS, f"/LOG={log_path}"]

    def run(self, exe: str, log_path: str) -> int:
        try:
            return self._run(self.command(exe, log_path), timeout=1800).returncode
        except (OSError, subprocess.SubprocessError):
            return -1


class LoopbackJson:
    def __init__(self, base: str = "http://127.0.0.1:8470", opener=None, ca_file: Path | None = None):
        handlers = []
        if ca_file is not None:
            handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(ca_file))))
        self.base, self._opener = base.rstrip("/"), opener or urllib.request.build_opener(*handlers)

    def get(self, path: str, timeout: float = 5.0) -> dict | None:
        try:
            with self._opener.open(urllib.request.Request(self.base + path), timeout=timeout) as r:
                return json.loads(r.read(65536))
        except urllib.error.HTTPError as exc:
            try:
                return json.loads(exc.read(65536))
            except Exception:
                return None
        except Exception:
            return None
