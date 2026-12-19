import json
import urllib.request

import pytest

from medverse_updater.net import CheckedRedirectHandler, NetError
from .conftest import EXE, make


def test_redirect_refuses_https_downgrade():
    with pytest.raises(NetError):
        CheckedRedirectHandler().redirect_request(urllib.request.Request("https://downloads.example/setup.exe"),
                                                 None, 302, "Found", {}, "http://downloads.example/setup.exe")


def test_unknown_database_revision_prevents_installer(world, server, key):
    server.publish(key, EXE)
    up, ports, _, _ = make(world, server, key)
    ports.health.get = lambda path: None
    result = up.run()
    assert result["code"] == "db_revision_unknown"
    assert "installer.run" not in world.calls


def test_rollback_restores_install_marker(world, server, key):
    server.publish(key, EXE)
    up, ports, _, _ = make(world, server, key)
    marker = world.home / "config" / "install.json"
    before = marker.read_bytes()
    def fail_installer(exe, log):
        marker.write_text(json.dumps({"version": "1.1"}))
        return 7
    ports.installer.run = fail_installer
    result = up.run()
    assert result["state"] == "rolled_back"
    assert marker.read_bytes() == before


def test_installer_changed_after_download_is_never_executed(world, server, key):
    server.publish(key, EXE)
    up, _, cfg, _ = make(world, server, key)
    def mutate():
        for exe in (cfg.updates / "downloads").glob("*.exe"):
            exe.write_bytes(b"changed")
    up._wait_until_safe = mutate
    result = up.run()
    assert result["state"] == "rolled_back"
    assert "installer.run" not in world.calls


def test_service_stops_before_backup_and_failed_backup_restarts_it(world, server, key):
    server.publish(key, EXE)
    up, _, _, _ = make(world, server, key)
    world.backup_fails = True
    result = up.run()
    assert result["code"] == "backup_failed"
    assert world.calls.index("service.stop") < world.calls.index("backup.create")
    assert world.running
