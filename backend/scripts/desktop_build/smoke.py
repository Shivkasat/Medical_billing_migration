"""
Smoke test of a COMPILED desktop service (TEST_MATRIX S2d-1). Works on Windows and Linux; needs the PostgreSQL 16 programs.

    python -m scripts.desktop_build smoke --dist <standalone folder> --pg-bin <PostgreSQL bin folder> [--expect-version X] [--report file]

It starts `<dist>/medverse_service` with DEPLOY_MODE=single in a scratch home, with its own ports, and checks: /healthz (version, mode,
database revision = the newest Alembic revision shipped in the build, i.e. the migrations really ran from the compiled program), that every
Super Admin / Sales Exec / Storefront / support-handoff URL is a 404 while the client login route answers, that no database password is in
the logs, that a second copy is refused (exit 4), that `stop` ends the service cleanly (exit 0) and leaves no PostgreSQL behind, and finally
runs the release check on the folder. Never prints a password. Exit 0 = every step PASS.
"""
from __future__ import annotations

from http.cookiejar import CookieJar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from . import release_check as rc

_REV = re.compile(r"""^revision\s*(?::\s*[\w\[\], ]+)?\s*=\s*['"]([^'"]+)['"]""", re.M)
_DOWN = re.compile(r"""^down_revision\s*(?::\s*[^=]+)?\s*=\s*(?:['"]([^'"]+)['"]|None)""", re.M)


def alembic_head(versions_dir: Path) -> str:
    """The revision that no other revision points to (what `alembic upgrade head` reaches)."""
    revs, downs = set(), set()
    for f in Path(versions_dir).glob("*.py"):
        text = f.read_text(encoding="utf-8")
        m = _REV.search(text)
        if m:
            revs.add(m.group(1))
        d = _DOWN.search(text)
        if d and d.group(1):
            downs.add(d.group(1))
    heads = revs - downs
    if len(heads) != 1:
        raise ValueError(f"expected one Alembic head, found {sorted(heads)}")
    return heads.pop()


def find_exe(dist: Path, name: str = "medverse_service") -> Path:
    for cand in (f"{name}.exe", f"{name}.bin", name):
        p = Path(dist) / cand
        if p.is_file():
            return p
    raise FileNotFoundError(f"{name} not found in {dist}")


def _http(url: str, method: str = "GET", timeout: float = 10.0, *, opener=None,
          csrf_token: str | None = None) -> tuple[int, str]:
    opener = opener or urllib.request.build_opener()
    headers = {"Content-Type": "application/json"} if method == "POST" else {}
    if method == "POST" and csrf_token:
        headers["X-CSRF-Token"] = csrf_token
    req = urllib.request.Request(url, method=method, data=b"{}" if method == "POST" else None,
                                 headers=headers)
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


class Smoke:
    def __init__(self, dist: Path, pg_bin: str, *, port: int = 8478, pg_port: int = 54378, expect_version: Optional[str] = None,
                 timeout: float = 240.0, report: Optional[Path] = None):
        self.dist, self.pg_bin, self.port, self.pg_port = Path(dist), pg_bin, port, pg_port
        self.expect_version, self.timeout, self.report = expect_version, timeout, report
        self.exe = find_exe(self.dist)
        self.home = Path(tempfile.mkdtemp(prefix="medverse-smoke-"))
        self.lines: list[str] = []
        self.failed = 0
        self.proc: Optional[subprocess.Popen] = None

    # environment: nothing from the developer's shell that could change the mode, the database or the secrets
    def env(self) -> dict:
        keep = {k: v for k, v in os.environ.items()
                if k.upper() in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC", "PATHEXT", "LANG", "LC_ALL", "HOME", "USERPROFILE",
                                 "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "ALLUSERSPROFILE", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "OS")}
        keep.update({"DEPLOY_MODE": "single", "MEDVERSE_HOME": str(self.home), "MEDVERSE_PORT": str(self.port),
                     "MEDVERSE_PG_PORT": str(self.pg_port), "MEDVERSE_PG_BIN": self.pg_bin, "APP_ENV": "production",
                     "PYTHONDONTWRITEBYTECODE": "1"})
        return keep

    def say(self, text: str) -> None:
        print(text, flush=True)
        self.lines.append(text)

    def step(self, name: str, ok: bool, detail: str = "") -> bool:
        self.say(f"{'PASS' if ok else 'FAIL'} {name}" + (f" - {detail}" if detail else ""))
        if not ok:
            self.failed += 1
        return ok

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def logs_text(self) -> str:
        out = []
        for p in (self.home / "logs").rglob("*") if (self.home / "logs").exists() else []:
            if p.is_file() and p.stat().st_size < 20_000_000:
                out.append(p.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(out)

    def run(self) -> int:
        t0 = time.time()
        self.say(f"smoke test of {self.exe} (home {self.home}, ports app {self.port} / pg {self.pg_port})")
        try:
            self._run(t0)
        finally:
            self._cleanup()
        self.say(f"Failed steps: {self.failed}")
        if self.report:
            Path(self.report).write_text("\n".join(self.lines) + "\n", encoding="utf-8")
            self.say(f"Report written to {self.report}")
        return 1 if self.failed else 0

    def _run(self, t0: float) -> None:
        out = open(self.home / "service.stdout.txt", "wb")
        self.proc = subprocess.Popen([str(self.exe), "run", "--pg-bin", self.pg_bin], env=self.env(), stdout=out, stderr=subprocess.STDOUT,
                                     cwd=str(self.home))
        health, last = None, ""
        cookies = CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))
        while time.time() - t0 < self.timeout:
            if self.proc.poll() is not None:
                break
            try:
                code, body = _http(self.url("/healthz"), timeout=3, opener=opener)
                last = f"{code} {body[:200]}"
                if code == 200:
                    health = json.loads(body)
                    break
            except (OSError, ValueError):
                pass
            time.sleep(1.0)
        started_in = time.time() - t0
        if health is None:
            tail = (self.home / "service.stdout.txt").read_bytes()[-1200:].decode("utf-8", "replace")
            self.step("S2d-1a service starts and /healthz answers", False,
                      f"exit={self.proc.poll()} last={last!r} output tail: {tail!r}")
            return
        self.step("S2d-1a service starts and /healthz answers", True, f"{started_in:.1f} s")
        head = alembic_head(self.dist / "alembic" / "versions")
        rev = (health.get("database") or {}).get("revision")
        self.step("S2d-1b migrations ran from the compiled program (revision = newest shipped revision)", rev == head, f"revision {rev}, head {head}")
        self.step("S2d-1c /healthz mode is single and version is the build's",
                  health.get("mode") == "single" and (self.expect_version is None or health.get("version") == self.expect_version),
                  f"mode={health.get('mode')} version={health.get('version')}")

        gone = [("GET", "/api/superadmin/clients"), ("POST", "/api/superadmin/login"), ("GET", "/api/sales-exec/me"),
                ("POST", "/api/sales-exec/login"), ("GET", "/api/storefront/admin/settings"), ("GET", "/api/storefront/public/shop"),
                ("GET", "/api/auth/support-handoff/abc"), ("GET", "/api/superadmin/clients/1/website/versions")]
        bad = []
        csrf_token = next((cookie.value for cookie in cookies if cookie.name == "csrf_token"), None)
        for method, path in gone:
            code, _ = _http(self.url(path), method, opener=opener, csrf_token=csrf_token)
            if code != 404:
                bad.append(f"{method} {path} -> {code}")
        self.step("X-8 every Super Admin / Sales Exec / Storefront / support-handoff URL is 404", not bad, "; ".join(bad))
        code, body = _http(self.url("/api/auth/me"))
        self.step("S2d-1d the client portal routes are compiled in (GET /api/auth/me without login = 403 JSON)",
                  code == 403 and '"success"' in body, f"{code} {body[:80]}")

        secrets = [p.read_text(encoding="utf-8").strip() for p in (self.home / "config").glob("*.key") if p.is_file()]
        text = self.logs_text() + (self.home / "service.stdout.txt").read_text(encoding="utf-8", errors="replace")
        leaked = [i for i, s in enumerate(secrets) if len(s) >= 8 and s in text]
        self.step("S2d-1e no key or password text in the logs", not leaked and len(secrets) >= 2, f"{len(secrets)} key files, leaked={leaked}")

        second = subprocess.run([str(self.exe), "run", "--pg-bin", self.pg_bin], env=self.env(), capture_output=True, timeout=120, cwd=str(self.home))
        self.step("S2d-1f a second copy is refused (exit 4)", second.returncode == 4, f"exit {second.returncode}")

        stop = subprocess.run([str(self.exe), "stop", "--timeout", "90"], env=self.env(), capture_output=True, timeout=150, cwd=str(self.home))
        try:
            code = self.proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            code = None
        self.step("S2d-1g stop command ends the service cleanly (exit 0)", stop.returncode == 0 and code == 0, f"stop exit {stop.returncode}, service exit {code}")
        pid_file = self.home / "data" / "pgdata" / "postmaster.pid"
        self.step("S2d-1h PostgreSQL is stopped too", not pid_file.exists(), "postmaster.pid still there" if pid_file.exists() else "")

        findings = rc.check_build(self.dist, role="service")
        bad = [f.line() for f in rc.failures(findings)]
        self.step("X-8 release check on the folder", not bad, f"{len(bad)} failure(s): " + " | ".join(bad[:5]))
        size = sum(f.stat().st_size for f in self.dist.rglob("*") if f.is_file())
        self.say(f"INFO size {size / 1e6:.0f} MB in {sum(1 for f in self.dist.rglob('*') if f.is_file())} files; first /healthz after {started_in:.1f} s")

    def _cleanup(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        postmaster = self.home / "data" / "pgdata" / "postmaster.pid"
        if postmaster.exists():                                   # a failed run must not leave a database server behind
            try:
                subprocess.run([str(Path(self.pg_bin) / ("pg_ctl.exe" if os.name == "nt" else "pg_ctl")), "stop", "-m", "immediate", "-D",
                                str(self.home / "data" / "pgdata")], capture_output=True, timeout=60)
            except (OSError, subprocess.SubprocessError):
                pass
        if not os.environ.get("MEDVERSE_SMOKE_KEEP"):
            shutil.rmtree(self.home, ignore_errors=True)


def main(argv=None) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="smoke")
    p.add_argument("--dist", required=True)
    p.add_argument("--pg-bin", required=True)
    p.add_argument("--port", type=int, default=8478)
    p.add_argument("--pg-port", type=int, default=54378)
    p.add_argument("--expect-version")
    p.add_argument("--timeout", type=float, default=240.0)
    p.add_argument("--report")
    a = p.parse_args(argv)
    try:
        s = Smoke(Path(a.dist), a.pg_bin, port=a.port, pg_port=a.pg_port, expect_version=a.expect_version, timeout=a.timeout,
                  report=Path(a.report) if a.report else None)
    except FileNotFoundError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    return s.run()


if __name__ == "__main__":
    sys.exit(main())
