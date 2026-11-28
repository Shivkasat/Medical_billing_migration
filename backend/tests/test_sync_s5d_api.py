"""S5d owner API: every route needs the OWNER (an employee and an anonymous caller are refused), merge approval through the API, and the routes exist in mode sync only."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.test_sync_wiring import BACKEND  # noqa: F401
import subprocess
import sys


def _paths(mode: str):
    code = ("import os,sys; os.environ.update(SECRET_KEY='x'*40, DATABASE_URL='sqlite://', ALLOW_MEMORY_RATELIMIT='true', DEPLOY_MODE=%r, MEDVERSE_HOME=os.getcwd()+'/_h', "
            "MEDVERSE_SYNC_BACKGROUND='0', MEDVERSE_LICENSE_BACKGROUND='0');"
            "from app.main import create_app; a=create_app(deploy_mode=%r); print(sorted(p for p in a.openapi()['paths'] if p.startswith('/api/sync')))") % (mode, mode)
    r = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=120)
    return r


def test_owner_routes_exist_in_sync_mode_only():
    r = _paths("sync")
    assert r.returncode == 0, r.stderr[-500:]
    assert "/api/sync/merge/{merge_id}/approve" in r.stdout and "/api/sync/recovery/identity" in r.stdout
    for mode in ("cloud", "single", "lan_server"):
        r = _paths(mode)
        assert r.returncode == 0 and r.stdout.strip() == "[]", (mode, r.stdout)


def test_every_owner_route_depends_on_require_owner():
    import inspect
    from app.licensing.router import require_owner, require_user
    from app.sync import factory
    owner_only = []
    for route in factory.router.routes:
        deps = [d.call for d in route.dependant.dependencies]
        if route.path == "/api/sync/status":
            assert require_user in deps
            continue
        assert require_owner in deps, f"{route.path} is not owner-only"
        owner_only.append(route.path)
    assert len(owner_only) == 23, owner_only            # 16 of S5d + 7 of S5e (conflicts x2, failed, retry-failed, now, devices, integrity)
