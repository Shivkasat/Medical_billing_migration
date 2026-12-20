"""Exercise frozen service startup and graceful restart using disposable homes only."""
from __future__ import annotations

import argparse
import json
import hashlib
from pathlib import Path
import subprocess
import time

import httpx

from scripts.lan_load.harness import Install, BACKEND
from app.desktop.svc_files import StatusFile, status_path


class FrozenInstall(Install):
    def __init__(self, home, pg_bin, executable):
        super().__init__(home, pg_bin)
        self.executable = executable
        for key in ("MEDVERSE_LICENSE_PUBLIC_KEYS_FILE", "MEDVERSE_ALLOW_DEV_LICENCE_KEYS"):
            self.env.pop(key, None)
        self.env.update(APP_ENV="production", MEDVERSE_LICENSE_BACKGROUND="0",
                        PYTHONDONTWRITEBYTECODE="1")

    @property
    def base_url(self):
        return f"{'https://localhost' if self.env['DEPLOY_MODE'] == 'lan_server' else 'http://127.0.0.1'}:{self.app_port}"

    def start(self, wait=240):
        self.generation += 1
        with (self.home.parent / f"service-{self.generation}.out").open("wb") as log:
            self.proc = subprocess.Popen([str(self.executable), "run"], cwd=BACKEND,
                                         env=self.env, stdout=log, stderr=subprocess.STDOUT)
        self.wait_healthy(wait)

    def health(self, timeout=2):
        verify = self.ca if self.env["DEPLOY_MODE"] == "lan_server" else True
        if verify is not True and not Path(verify).is_file():
            return None, None
        try:
            response = httpx.get(self.base_url + "/healthz", verify=verify, timeout=timeout)
            return response.status_code, response.json()
        except (OSError, httpx.HTTPError, ValueError):
            return None, None

    def graceful_stop(self):
        result = subprocess.run([str(self.executable), "stop", "--timeout", "85"],
                                env=self.env, cwd=BACKEND, capture_output=True, text=True, timeout=100)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        self.proc.wait(20)
        if self.proc.returncode != 0 or self.manager().status().running:
            raise RuntimeError("Service or PostgreSQL did not stop cleanly")


def run(options):
    work = options.work.resolve()
    if work.exists():
        raise RuntimeError("Use a new evidence directory")
    work.mkdir(parents=True)
    with options.exe.open("rb") as binary:
        executable_hash = hashlib.file_digest(binary, "sha256").hexdigest()
    report = {"executable": str(options.exe.resolve()), "executable_sha256": executable_hash, "expected_version": options.version, "modes": [], "ok": False}
    try:
        for mode in ("single", "lan_server", "sync"):
            install = FrozenInstall(work / mode / "home", str(options.pg_bin.resolve()), options.exe.resolve())
            install.env["DEPLOY_MODE"] = mode
            item = {"mode": mode, "ok": False}
            report["modes"].append(item)
            started = time.monotonic()
            try:
                install.start()
                code, health = install.health()
                if code != 200 or health.get("version") != options.version or health.get("mode") != mode:
                    raise RuntimeError(f"Unexpected health response: {code} {health}")
                first = StatusFile.read(status_path(install.paths))
                install.graceful_stop()
                if StatusFile.read(status_path(install.paths)).get("state") != "stopped":
                    raise RuntimeError("Stopped status not published")
                install.start()
                second = StatusFile.read(status_path(install.paths))
                if first.get("pid") == second.get("pid"):
                    raise RuntimeError("Restart did not create a new process")
                install.graceful_stop()
                item.update(ok=True, health=health, elapsed_seconds=round(time.monotonic() - started, 2))
                print(f"PASS {mode}: frozen startup, stop, restart, stop", flush=True)
            finally:
                install.cleanup()
        report["ok"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, type=Path)
    parser.add_argument("--pg-bin", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--version", required=True)
    run(parser.parse_args())
