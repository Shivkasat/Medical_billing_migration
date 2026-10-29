"""Shared helpers + fixtures for the Custom Website Manager release-1 tests (build / publish / rollback / gateway)."""
import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from app.config import settings as real_settings
from app.core import site_gateway, website_build
from app.database import SessionLocal
from app.models.website import WebsiteVersion
from tests.test_website_manager import BASE, _admin_login, _up, make_zip

INLINE_BOOT = "window.__boot=1;"
SW = "Spec-Marker"


def site_files(marker="A", extra=None):
    html = (f'<!doctype html><html><head><title>{marker}</title></head><body><div id="root">SITE-{marker}</div>'
            f'<script>{INLINE_BOOT}</script><script src="/assets/app-abcdef12.js"></script></body></html>')
    files = {"index.html": html, "assets/app-abcdef12.js": f'fetch("/api/storefront/public/home"); /* {marker} */',
             "assets/site.css": "body{margin:0}", "robots.txt": "User-agent: *",
             "assets/app-abcdef12.js.map": "{}", "src/main.ts": "export {}", "README.md": "# not served",
             "assets/icon.svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
             "api/leak.json": '{"leak": true}'}
    files.update(extra or {})
    return files


def site_zip(marker="A", extra=None) -> bytes:
    return make_zip(site_files(marker, extra))


@pytest.fixture()
def serving(monkeypatch):
    """Switch the gateway on (settings is a frozen dataclass: replace the module-level reference) and disable the host cache."""
    from app.routers import website_manager, website_publish
    new = dataclasses.replace(real_settings, website_serving_enabled=True, website_host_cache_seconds=0.0)
    for mod in (site_gateway, website_build, website_manager, website_publish):
        monkeypatch.setattr(mod, "settings", new)
    site_gateway.invalidate_cache()
    yield new
    site_gateway.invalidate_cache()


@pytest.fixture()
def admin(client, db):
    _admin_login(client, db)
    return client


class Api:
    """Super Admin calls for one client."""

    def __init__(self, c, cid):
        self.c, self.cid = c, cid
        self.base = f"{BASE}/clients/{cid}/website"

    def upload(self, raw, **kw):
        return _up(self.c, self.cid, raw, **kw)

    def build(self, vid):
        return self.c.post(f"{self.base}/versions/{vid}/build")

    def publish(self, vid, expected, reason=""):
        return self.c.post(f"{self.base}/publish", json={"version_id": vid, "expected_live_version_id": expected, "reason": reason})

    def rollback(self, expected, to=None, reason=""):
        body = {"expected_live_version_id": expected, "reason": reason}
        if to is not None:
            body["to_version_id"] = to
        return self.c.post(f"{self.base}/rollback", json=body)

    def unpublish(self, expected, reason=""):
        return self.c.post(f"{self.base}/unpublish", json={"expected_live_version_id": expected, "reason": reason})

    def state(self):
        return self.c.get(f"{self.base}/publication").json()

    def ready_version(self, raw=None, marker="A"):
        """Upload + queue + let the worker process it. Returns the version id."""
        r = self.upload(raw if raw is not None else site_zip(marker))
        assert r.status_code == 200, r.text
        vid = r.json()["version"]["id"]
        b = self.build(vid)
        assert b.status_code == 202, b.text
        assert website_build.tick(SessionLocal)["ready"] == 1
        return vid

    def live_id(self):
        return self.state()["publication"]["live_version_id"]


def version_no(db, vid):
    db.expire_all()
    return db.get(WebsiteVersion, vid).version_no


def web():
    """A cookie-less public visitor client (separate jar from the Super Admin client)."""
    from app.main import app
    return TestClient(app)


def body_text(r):
    return r.content.decode("utf-8", "replace")
