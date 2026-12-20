"""Portable real-process startup/stop/restart gates, including Windows.

Uses only disposable clusters and ports. This is not a WinSW/installer/UI test.
"""
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from scripts.lan_load.harness import Install, BACKEND
from app.desktop.svc_files import StatusFile, status_path

PG_BIN = os.environ.get("MEDVERSE_TEST_PG_BIN", "")
pytestmark = pytest.mark.skipif(not PG_BIN, reason="Set MEDVERSE_TEST_PG_BIN for isolated real-process tests")


class PortableInstall(Install):
    @property
    def base_url(self):
        return f"{'https://localhost' if self.env['DEPLOY_MODE'] == 'lan_server' else 'http://127.0.0.1'}:{self.app_port}"

    def health(self, timeout=2):
        try:
            verify = self.ca if self.env["DEPLOY_MODE"] == "lan_server" else True
            if verify != True and not Path(verify).is_file():
                return None, None
            response = httpx.get(self.base_url + "/healthz", verify=verify, timeout=timeout)
            return response.status_code, response.json()
        except (OSError, httpx.HTTPError, ValueError):
            return None, None

    def graceful_stop(self):
        result = subprocess.run([sys.executable, "-m", "app.desktop.medverse_service", "stop", "--timeout", "75"],
            cwd=BACKEND, env=self.env, capture_output=True, text=True, timeout=85)
        assert result.returncode == 0, result.stdout + result.stderr
        self.proc.wait(15)
        assert self.proc.returncode == 0
        assert not self.manager().status().running


@pytest.mark.parametrize("mode", ["single", "lan_server", "sync"])
def test_production_mode_starts_stops_and_restarts_without_developer_server(tmp_path, mode):
    install = PortableInstall(tmp_path / "home", PG_BIN)
    install.env.update(DEPLOY_MODE=mode, APP_ENV="production", MEDVERSE_LICENSE_BACKGROUND="0")
    try:
        install.start(180)
        status, health = install.health()
        assert status == 200 and health["mode"] == mode
        first = StatusFile.read(status_path(install.paths))
        assert first["state"] == "running"
        install.graceful_stop()
        assert StatusFile.read(status_path(install.paths))["state"] == "stopped"
        install.start(90)
        assert install.health()[0] == 200
        second = StatusFile.read(status_path(install.paths))
        assert second["pid"] != first["pid"]
        install.graceful_stop()
    finally:
        install.cleanup()
