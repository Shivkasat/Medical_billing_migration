"""S6b: the updater's 'safe to update' question (app/desktop/update_gate.py)."""
import asyncio
import json
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.desktop import update_gate as G
from app.main import create_app

NO_DIST = Path(__file__).resolve().parent / "_no_frontend_dist_here"


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_tracker_counts_and_grace():
    c = Clock(); t = G.ActivityTracker(c)
    assert G.reasons_not_safe(t) == []
    t.begin()
    assert G.reasons_not_safe(t) == ["request_in_progress"]
    t.end()
    assert G.reasons_not_safe(t) == ["recent_write"]
    c.t += G.GRACE_SECONDS + 0.1
    assert G.reasons_not_safe(t) == []


def test_tracker_end_without_begin_never_goes_negative():
    t = G.ActivityTracker(Clock()); t.end(); t.end()
    assert t.snapshot()[0] == 0


def test_middleware_counts_a_slow_post_and_ignores_get_and_update_paths():
    t = G.ActivityTracker(Clock())
    seen = []

    async def inner(scope, receive, send):
        seen.append(t.snapshot()[0])

    async def run():
        mw = G.ActivityMiddleware(inner, t)
        for method, path in (("POST", "/api/sales"), ("PUT", "/x"), ("PATCH", "/x"), ("DELETE", "/x"), ("GET", "/api/sales"), ("POST", "/api/update/safe"), ("OPTIONS", "/x")):
            await mw({"type": "http", "method": method, "path": path}, None, None)
        await mw({"type": "websocket", "path": "/ws"}, None, None)
    asyncio.run(run())
    assert seen == [1, 1, 1, 1, 0, 0, 0, 0]
    assert t.snapshot()[0] == 0                               # every request released its count


def test_middleware_releases_the_count_when_the_request_fails():
    t = G.ActivityTracker(Clock())

    async def boom(scope, receive, send):
        raise RuntimeError("x")

    async def run():
        with pytest.raises(RuntimeError):
            await G.ActivityMiddleware(boom, t)({"type": "http", "method": "POST", "path": "/api/sales"}, None, None)
    asyncio.run(run())
    assert t.snapshot()[0] == 0


def test_sync_cycle_in_progress_blocks():
    class Agent:
        lock = threading.RLock()
    a = Agent(); t = G.ActivityTracker(Clock())
    assert G.reasons_not_safe(t, a) == []
    got, release = threading.Event(), threading.Event()

    def hold():
        with a.lock:
            got.set(); release.wait(5)
    th = threading.Thread(target=hold); th.start(); got.wait(5)
    try:
        assert G.reasons_not_safe(t, a) == ["sync_cycle_running"]
    finally:
        release.set(); th.join()
    assert G.reasons_not_safe(t, a) == []


@pytest.mark.parametrize("mode", ["single", "lan_server", "sync"])
def test_endpoint_loopback_only_and_reports_busy(mode):
    app = create_app(frontend_dist=NO_DIST, deploy_mode=mode)
    local = TestClient(app, client=("127.0.0.1", 5000))
    assert local.get("/api/update/safe").json() == {"safe": True, "reasons": []}
    app.state.update_activity.begin()
    assert local.get("/api/update/safe").json() == {"safe": False, "reasons": ["request_in_progress"]}
    app.state.update_activity.end()
    for host in ("192.168.1.20", "10.0.0.5", "testclient"):   # a LAN client must not be able to ask
        r = TestClient(app, client=(host, 5000)).get("/api/update/safe")
        assert r.status_code == 403 and "safe" not in r.text
    assert TestClient(app, client=("::1", 5000)).get("/api/update/safe").status_code == 200


def test_endpoint_exists_only_in_desktop_modes():
    cloud = create_app(frontend_dist=NO_DIST, deploy_mode="cloud")
    assert not any(getattr(r, "path", "").startswith("/api/update") for r in cloud.routes)
    assert not hasattr(cloud.state, "update_activity")


def test_a_real_post_is_counted_while_it_runs():
    app = create_app(frontend_dist=NO_DIST, deploy_mode="single")
    inside, release = threading.Event(), threading.Event()
    from fastapi import APIRouter
    r = APIRouter()

    @r.post("/api/_slow_test")
    def slow():
        inside.set(); release.wait(5)
        return {"ok": True}
    app.include_router(r)
    out = {}

    def call():
        out["r"] = TestClient(app, client=("127.0.0.1", 1)).post("/api/_slow_test")
    th = threading.Thread(target=call); th.start(); inside.wait(5)
    try:
        assert TestClient(app, client=("127.0.0.1", 2)).get("/api/update/safe").json()["reasons"] == ["request_in_progress"]
    finally:
        release.set(); th.join()
    assert out["r"].status_code == 200


def test_last_result_reads_the_updater_file(tmp_path, monkeypatch):
    from app.licensing.router import require_owner
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path))
    app = create_app(frontend_dist=NO_DIST, deploy_mode="single")
    app.dependency_overrides[require_owner] = lambda: object()
    c = TestClient(app, client=("127.0.0.1", 1))
    assert c.get("/api/update/last-result").json() == {"state": "none"}
    (tmp_path / "updates").mkdir()
    (tmp_path / "updates" / G.LAST_RESULT_NAME).write_text(json.dumps({"state": "rolled_back", "from_version": "1.0", "to_version": "1.1", "message": "m", "secret": "x"}))
    body = c.get("/api/update/last-result").json()
    assert body["state"] == "rolled_back" and "secret" not in body
    (tmp_path / "updates" / G.LAST_RESULT_NAME).write_text("{not json")
    assert c.get("/api/update/last-result").json() == {"state": "none"}


def test_last_result_needs_the_owner():
    app = create_app(frontend_dist=NO_DIST, deploy_mode="single")
    r = TestClient(app, client=("127.0.0.1", 1)).get("/api/update/last-result")
    assert r.status_code in (401, 403)
