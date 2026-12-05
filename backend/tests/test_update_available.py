"""S6c: 'a new version is available' (updates/available.json written by `medverse_updater check`) shown through GET /api/update/last-result."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.desktop import update_gate as G
from app.main import create_app

NO_DIST = Path(__file__).resolve().parent / "_no_frontend_dist_here"


def client(tmp_path, monkeypatch, version="1.0", mode="single"):
    from app.licensing.router import require_owner
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path))
    monkeypatch.setattr("app.version.app_version", lambda: version)
    app = create_app(frontend_dist=NO_DIST, deploy_mode=mode)
    app.dependency_overrides[require_owner] = lambda: object()
    (tmp_path / "updates").mkdir(exist_ok=True)
    return TestClient(app, client=("127.0.0.1", 1))


def put(tmp_path, **doc):
    base = {"version": "1.1", "installed_version": "1.0", "channel": "stable", "notes": "Faster billing.", "released_at": "2026-12-01T00:00:00Z", "checked_at": "2026-12-02T10:00:00Z"}
    base.update(doc)
    (tmp_path / "updates" / G.AVAILABLE_NAME).write_text(json.dumps(base))


def test_no_file_keeps_the_old_answer_exactly(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    assert c.get("/api/update/last-result").json() == {"state": "none"}                      # the S6b shape is unchanged: no 'available' key


def test_available_update_is_added_to_the_answer(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    put(tmp_path)
    body = c.get("/api/update/last-result").json()
    assert body["state"] == "none" and body["available"]["version"] == "1.1" and body["available"]["notes"] == "Faster billing."


def test_available_comes_next_to_a_failed_last_result(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    (tmp_path / "updates" / G.LAST_RESULT_NAME).write_text(json.dumps({"state": "rolled_back", "message": "m"}))
    put(tmp_path)
    body = c.get("/api/update/last-result").json()
    assert body["state"] == "rolled_back" and body["available"]["version"] == "1.1"


@pytest.mark.parametrize("running,offered,shown", [("1.0", "1.1", True), ("1.1", "1.1", False), ("1.2", "1.1", False), ("1.10", "1.9", False), ("1.9", "1.10", True),
                                                   ("1.0.0", "1.0.1", True), ("1.0", "1.1-beta.1", True), ("1.1-beta.1", "1.1", True), ("1.1", "1.1-rc.1", False),
                                                   ("0.0.0-dev", "0.0.1", True)])
def test_only_a_newer_version_than_the_running_one_is_shown(tmp_path, monkeypatch, running, offered, shown):
    c = client(tmp_path, monkeypatch, version=running)
    put(tmp_path, version=offered)
    assert ("available" in c.get("/api/update/last-result").json()) is shown


@pytest.mark.parametrize("text", ["{not json", "[]", "null", json.dumps({"no_version": 1}), json.dumps({"version": "banana"}), json.dumps({"version": 5})])
def test_a_broken_file_is_ignored_not_an_error(tmp_path, monkeypatch, text):
    c = client(tmp_path, monkeypatch)
    (tmp_path / "updates" / G.AVAILABLE_NAME).write_text(text)
    r = c.get("/api/update/last-result")
    assert r.status_code == 200 and "available" not in r.json()


def test_only_the_known_fields_are_returned(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    put(tmp_path, path_on_disk="C:\\secret", token="x")
    av = c.get("/api/update/last-result").json()["available"]
    assert set(av) <= set(G.AVAILABLE_FIELDS) and "token" not in av


def test_a_list_instead_of_an_object_in_the_result_file_is_not_a_crash(tmp_path, monkeypatch):
    c = client(tmp_path, monkeypatch)
    (tmp_path / "updates" / G.LAST_RESULT_NAME).write_text("[1, 2]")
    assert c.get("/api/update/last-result").json() == {"state": "none"}


def test_still_owner_only_and_desktop_only(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDVERSE_HOME", str(tmp_path))
    put_dir = tmp_path / "updates"; put_dir.mkdir()
    app = create_app(frontend_dist=NO_DIST, deploy_mode="single")
    assert TestClient(app, client=("127.0.0.1", 1)).get("/api/update/last-result").status_code in (401, 403)
    cloud = create_app(frontend_dist=NO_DIST, deploy_mode="cloud")
    assert not any(getattr(r, "path", "").startswith("/api/update") for r in cloud.routes)


def test_version_key_orders_like_the_release_tool():
    k = G._version_key
    assert k("1.9") < k("1.10") < k("1.10.1") and k("1.1-beta.1") < k("1.1-beta.2") < k("1.1-rc.1") < k("1.1") and k("x") is None and k(None) is None


def test_ordering_agrees_with_the_updaters_own_parser():
    """The updater decides what is newer; this screen must never disagree with it. Loaded by path (the backend never imports the updater)."""
    import importlib.util, itertools
    path = Path(__file__).resolve().parents[2] / "updater" / "medverse_updater" / "verify.py"
    if not path.is_file():
        pytest.skip("updater/ is not next to backend/")
    spec = importlib.util.spec_from_file_location("_updater_verify", path); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    versions = ["1.0", "1.0.1", "1.1-beta.1", "1.1-beta.2", "1.1-rc.1", "1.1", "1.10", "1.9", "2.0-beta.1", "2.0"]
    for a, b in itertools.product(versions, versions):
        assert (G._version_key(a) < G._version_key(b)) == (mod.parse_version(a) < mod.parse_version(b)), (a, b)
