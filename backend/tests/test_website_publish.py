"""
Custom Website Manager release 1 - processing (worker), publish, rollback, unpublish, audit trail, permissions.
The serving side (gateway) is in test_site_gateway.py.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.core import website_build, website_publish as wp
from app.database import SessionLocal
from app.models.platform import PlatformAuditLog
from app.models.website import WebsitePackage, WebsiteVersion
from app.models.website_publish import WebsiteBuild, WebsiteFile, WebsitePublication, WebsitePublishEvent
from tests.test_website_manager import BASE, GOOD, INDEX, _client_row, _up, make_zip
from tests.website_helpers import Api, admin, serving, site_zip, version_no  # noqa: F401  (fixtures)


# ── processing: outside the request, same validator, source never executed ─────────────────────

def test_build_is_queued_by_the_request_and_processed_by_the_worker(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    vid = api.upload(site_zip("A")).json()["version"]["id"]
    r = api.build(vid)
    assert r.status_code == 202 and r.json()["build_status"] == "queued"
    assert db.query(WebsiteFile).filter_by(version_id=vid).count() == 0          # nothing was extracted inside the request
    assert api.state()["versions"][str(vid)]["build_status"] == "queued"
    assert website_build.tick(SessionLocal) == {"ready": 1, "failed": 0, "build_unavailable": 0}
    db.expire_all()
    b = db.query(WebsiteBuild).filter_by(version_id=vid).one()
    paths = {f.path for f in db.query(WebsiteFile).filter_by(version_id=vid).all()}
    assert b.status == "ready" and b.file_count == len(paths) and b.manifest_sha256
    # only web files are served: no source map, no TypeScript source, no readme
    assert paths == {"index.html", "assets/app-abcdef12.js", "assets/site.css", "robots.txt", "assets/icon.svg", "api/leak.json"}
    idx = db.query(WebsiteFile).filter_by(version_id=vid, path="index.html").one()
    hashes = json.loads(idx.inline_hashes)
    assert len(hashes["script"]) == 1 and hashes["script"][0].startswith("sha256-")      # the inline boot script is allowed by hash
    assert db.query(WebsiteFile).filter_by(version_id=vid, path="assets/site.css").one().inline_hashes is None


def test_worker_main_pass_processes_queued_builds(admin, db, serving):
    from app import worker
    c = _client_row(db)
    api = Api(admin, c.id)
    vid = api.upload(site_zip()).json()["version"]["id"]
    api.build(vid)
    assert worker.main(["--once"]) == 0
    db.expire_all()
    assert db.query(WebsiteBuild).filter_by(version_id=vid).one().status == "ready"


def test_build_endpoint_rules(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    rejected = api.upload(make_zip({"nope.html": "x"})).json()["version"]["id"]
    assert api.build(rejected).status_code == 409
    vid = api.upload(site_zip()).json()["version"]["id"]
    assert api.build(vid).status_code == 202
    again = api.build(vid)
    assert again.status_code == 200 and "already queued" in again.json()["message"]      # idempotent
    website_build.tick(SessionLocal)
    assert "already ready" in api.build(vid).json()["message"]
    assert api.build(999999).status_code == 404


def test_source_projects_are_not_built_while_the_runner_is_off(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    pkg = json.dumps({"name": "shop", "scripts": {"build": "vite build"}, "devDependencies": {"vite": "^5"}})
    vid = api.upload(make_zip({"package.json": pkg, "index.html": "<div id=root></div>", "src/main.tsx": "export {}"})).json()["version"]["id"]
    r = api.build(vid)
    assert r.status_code == 409 and "build runner" in r.json()["error"]
    # even when a row is queued behind the endpoint's back, the worker refuses and runs nothing
    website_build.enqueue(db, db.get(WebsiteVersion, vid), "test")
    db.commit()
    assert website_build.tick(SessionLocal)["build_unavailable"] == 1
    db.expire_all()
    assert db.query(WebsiteBuild).filter_by(version_id=vid).one().status == "build_unavailable"
    assert db.query(WebsiteFile).filter_by(version_id=vid).count() == 0


def test_tampered_stored_zip_is_not_processed(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    vid = api.upload(site_zip()).json()["version"]["id"]
    api.build(vid)
    pkg = db.query(WebsitePackage).filter_by(version_id=vid).one()
    pkg.data = site_zip("EVIL")                         # different bytes than the sha256 recorded at upload
    db.commit()
    assert website_build.tick(SessionLocal)["failed"] == 1
    db.expire_all()
    b = db.query(WebsiteBuild).filter_by(version_id=vid).one()
    assert b.status == "failed" and "checksum" in b.error
    assert db.query(WebsiteFile).filter_by(version_id=vid).count() == 0


def test_served_size_cap_and_unexpected_errors_fail_the_build_not_the_worker(admin, db, serving, monkeypatch):
    import dataclasses
    c = _client_row(db)
    api = Api(admin, c.id)
    vid = api.upload(site_zip()).json()["version"]["id"]
    api.build(vid)
    monkeypatch.setattr(website_build, "settings", dataclasses.replace(serving, website_max_served_bytes=100))
    assert website_build.tick(SessionLocal)["failed"] == 1
    db.expire_all()
    assert "larger than" in db.query(WebsiteBuild).filter_by(version_id=vid).one().error
    monkeypatch.setattr(website_build, "settings", serving)
    assert api.build(vid).status_code == 202            # a failed build can be queued again
    monkeypatch.setattr(website_build, "_extract", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert website_build.tick(SessionLocal)["failed"] == 1          # never raises out of the worker
    db.expire_all()
    assert "unexpectedly" in db.query(WebsiteBuild).filter_by(version_id=vid).one().error


def test_stale_building_row_is_recovered(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    vid = api.upload(site_zip()).json()["version"]["id"]
    api.build(vid)
    b = db.query(WebsiteBuild).filter_by(version_id=vid).one()
    b.status, b.claimed_at, b.attempts = "building", datetime.now(timezone.utc) - timedelta(minutes=30), 1
    db.commit()
    assert website_build.tick(SessionLocal)["ready"] == 1
    b.status, b.claimed_at, b.attempts = "building", datetime.now(timezone.utc) - timedelta(minutes=30), website_build.MAX_ATTEMPTS
    db.commit()
    with SessionLocal() as s:
        assert website_build.claim_next(s) is None
    db.expire_all()
    assert db.query(WebsiteBuild).filter_by(version_id=vid).one().status == "failed"


# ── publish / activation ───────────────────────────────────────────────────────────────────────

def test_publish_needs_a_ready_build(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    vid = api.upload(site_zip()).json()["version"]["id"]
    r = api.publish(vid, None)
    assert r.status_code == 409 and "Build it first" in r.json()["error"]
    api.build(vid)
    assert api.publish(vid, None).status_code == 409                       # queued is not ready
    assert db.query(WebsitePublication).count() == 0
    rej = api.upload(make_zip({"nope.html": "x"})).json()["version"]["id"]
    assert api.publish(rej, None).status_code == 409


def test_publish_sets_only_the_publication_and_writes_the_audit_trail(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1 = api.ready_version(marker="A")
    r = api.publish(v1, None, reason="first go")
    assert r.status_code == 200 and r.json()["to"] == v1 and "Verify" in r.json()["message"]
    st = api.state()
    assert st["publication"]["live_version_id"] == v1 and st["publication"]["verified"] is False
    assert st["versions"][str(v1)]["deployment_status"] == "live" and st["versions"][str(v1)]["is_live"] is True
    db.expire_all()
    assert db.get(WebsiteVersion, v1).is_current is False                   # "selected" is a different thing
    ev = db.query(WebsitePublishEvent).filter_by(client_id=c.id).one()
    assert (ev.action, ev.to_version_id, ev.from_version_id, ev.actor, ev.reason) == ("publish", v1, None, "root", "first go")
    assert db.query(PlatformAuditLog).filter_by(action="website.publish", target_client_id=c.id).count() == 1
    ov = admin.get(f"{BASE}/clients/{c.id}/website").json()
    assert ov["deployment"]["available"] is True and ov["publication"]["live_version_id"] == v1


def test_expected_live_version_is_required_and_checked(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1, v2 = api.ready_version(marker="A"), api.ready_version(marker="B")
    assert admin.post(f"{api.base}/publish", json={"version_id": v1}).status_code == 400        # field missing entirely
    assert api.publish(v1, 12345).status_code == 409                                              # wrong expectation (nothing live)
    assert api.publish(v1, None).status_code == 200
    assert api.publish(v2, None).status_code == 409                                               # stale screen: something is live now
    assert api.publish(v1, v1).status_code == 409                                                 # already live
    assert api.live_id() == v1
    assert api.publish(v2, v1).status_code == 200 and api.live_id() == v2


def test_publication_switch_is_atomic(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1, v2 = api.ready_version(marker="A"), api.ready_version(marker="B")
    api.publish(v1, None)
    client = db.get(type(c), c.id)

    def failing_audit(action, details):
        raise RuntimeError("audit write failed")

    with pytest.raises(RuntimeError):
        wp.activate(db, client, "publish", v2, v1, "root", "127.0.0.1", "", failing_audit)
    db.expire_all()
    assert api.live_id() == v1                                       # the previous site is still live
    assert db.query(WebsitePublishEvent).filter_by(client_id=c.id).count() == 1


def test_a_changed_build_cannot_be_published(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1 = api.ready_version(marker="A")
    db.query(WebsiteFile).filter_by(version_id=v1, path="assets/site.css").one().data = b"tampered"
    db.query(WebsiteFile).filter_by(version_id=v1, path="assets/site.css").one().sha256 = "0" * 64
    db.commit()
    r = api.publish(v1, None)
    assert r.status_code == 409 and "incomplete or changed" in r.json()["error"]
    db.query(WebsiteFile).filter_by(version_id=v1, path="index.html").delete()
    db.commit()
    assert api.publish(v1, None).status_code == 409


# ── rollback / unpublish ───────────────────────────────────────────────────────────────────────

def test_rollback_restores_the_previous_version_and_is_audited(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1, v2, v3 = (api.ready_version(marker=m) for m in "ABC")
    assert api.rollback(None).status_code == 409                       # nothing published yet
    api.publish(v1, None)
    assert api.rollback(v1).status_code == 409                         # no earlier version
    api.publish(v2, v1)
    assert api.state()["publication"]["rollback_target_id"] == v1
    r = api.rollback(v2, reason="v2 looks wrong")
    assert r.status_code == 200 and r.json()["to"] == v1 and api.live_id() == v1
    assert api.rollback(v2).status_code == 409                         # stale expectation
    assert api.rollback(v1, to=v3).status_code == 409                  # v3 was never published
    st = api.state()
    assert st["versions"][str(v2)]["deployment_status"] == "previous"
    assert [h["action"] for h in st["history"]] == ["rollback", "publish", "publish"]
    assert st["history"][0]["reason"] == "v2 looks wrong" and st["history"][0]["to_version_no"] == version_no(db, v1)
    assert db.query(PlatformAuditLog).filter_by(action="website.rollback").count() == 1
    # rolling back to an explicit earlier target and forward again
    assert api.publish(v2, v1).status_code == 200
    assert api.rollback(v2, to=v1).status_code == 200 and api.live_id() == v1


def test_rollback_target_skips_versions_that_can_no_longer_go_live(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1, v2, v3 = (api.ready_version(marker=m) for m in "ABC")
    api.publish(v1, None)
    api.publish(v2, v1)
    api.publish(v3, v2)
    admin.delete(f"{api.base}/versions/{v2}")                          # v2 is gone; v1 still can be the target
    assert api.state()["publication"]["rollback_target_id"] == v1
    assert api.rollback(v3).status_code == 200 and api.live_id() == v1


def test_unpublish_returns_to_the_builtin_storefront(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1 = api.ready_version()
    assert api.unpublish(None).status_code == 409                      # nothing live
    api.publish(v1, None)
    assert api.unpublish(999).status_code == 409                       # stale expectation
    assert api.unpublish(v1, reason="pause").status_code == 200
    assert api.live_id() is None and db.query(WebsitePublication).count() == 0
    assert [h["action"] for h in api.state()["history"]] == ["unpublish", "publish"]
    assert api.publish(v1, None).status_code == 200                    # can be published again


def test_a_live_version_cannot_be_deleted_and_delete_cleans_the_processed_files(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1, v2 = api.ready_version(marker="A"), api.ready_version(marker="B")
    api.publish(v1, None)
    r = admin.delete(f"{api.base}/versions/{v1}")
    assert r.status_code == 409 and "LIVE" in r.json()["error"]
    assert admin.delete(f"{api.base}/versions/{v2}").status_code == 200
    assert db.query(WebsiteFile).filter_by(version_id=v2).count() == 0 and db.query(WebsiteBuild).filter_by(version_id=v2).count() == 0
    api.unpublish(v1)
    assert admin.delete(f"{api.base}/versions/{v1}").status_code == 200


def test_select_does_not_publish(admin, db, serving):
    c = _client_row(db)
    api = Api(admin, c.id)
    v1 = api.ready_version()
    r = admin.post(f"{api.base}/versions/{v1}/select")
    assert r.status_code == 200 and "NOT deployed" in r.json()["message"]
    assert api.live_id() is None and db.query(WebsitePublication).count() == 0


# ── permissions and tenant isolation of the manager API ───────────────────────────────────────

def test_every_new_endpoint_needs_a_super_admin_before_anything_else(client, db):
    c = _client_row(db)
    b = f"{BASE}/clients/{c.id}/website"
    for method, url, body in (("get", f"{b}/publication", None), ("post", f"{b}/versions/1/build", None),
                              ("post", f"{b}/publish", {"version_id": 1, "expected_live_version_id": None}),
                              ("post", f"{b}/rollback", {"expected_live_version_id": None}),
                              ("post", f"{b}/unpublish", {"expected_live_version_id": None}), ("post", f"{b}/verify", None),
                              ("post", f"{BASE}/clients/999/website/publish", {"version_id": 1, "expected_live_version_id": None})):
        r = getattr(client, method)(url, **({"json": body} if body is not None else {}))
        assert r.status_code == 403, (method, url)


def test_client_owner_cannot_publish(client, db, make_tenant):
    c, _ = make_tenant()
    assert client.post("/api/auth/login", json={"username": "ownerA", "password": "correct-horse-battery"}).status_code == 200
    r = client.post(f"{BASE}/clients/{c.id}/website/publish", json={"version_id": 1, "expected_live_version_id": None})
    assert r.status_code == 403


def test_versions_of_another_client_cannot_be_built_or_published(admin, db, serving):
    a = _client_row(db, "A", "9990001111")
    b = _client_row(db, "B", "9990002222")
    api_a, api_b = Api(admin, a.id), Api(admin, b.id)
    va = api_a.ready_version(marker="A")
    assert api_b.build(va).status_code == 404
    assert api_b.publish(va, None).status_code == 404
    assert api_b.rollback(None, to=va).status_code in (404, 409)
    assert api_b.live_id() is None
    api_a.publish(va, None)
    assert api_b.state()["publication"]["live_version_id"] is None and api_b.state()["history"] == []
    assert api_b.unpublish(None).status_code == 409                    # B has nothing live; A is untouched
    assert api_a.live_id() == va
    assert admin.post(f"{BASE}/clients/99999/website/publish", json={"version_id": va, "expected_live_version_id": None}).status_code == 404
