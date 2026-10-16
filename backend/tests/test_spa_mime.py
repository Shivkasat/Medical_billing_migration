"""Step 10c fix - the stylesheet is served as text/css even when the machine's MIME registry is wrong.

Seen on a real Windows PC: Python's mimetypes said `.css` = application/x-css, the browser refused the stylesheet
(every response has `X-Content-Type-Options: nosniff`) and the app showed up unstyled.
"""
import mimetypes

import pytest
from fastapi.testclient import TestClient

from app.core import spa
from app.main import create_app


@pytest.fixture()
def dist(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root>SHELL</div>", encoding="utf-8")
    (tmp_path / "assets" / "index-abc123.css").write_text("body{margin:0}", encoding="utf-8")
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "assets" / "logo-abc123.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    (tmp_path / "robots.txt").write_text("User-agent: *", encoding="utf-8")
    return tmp_path


@pytest.fixture()
def broken_registry():
    """What a damaged Windows registry makes `mimetypes` answer."""
    mimetypes.add_type("application/x-css", ".css")
    mimetypes.add_type("text/plain", ".js")
    mimetypes.add_type("application/octet-stream", ".svg")
    yield
    spa._pin_mime_types()          # leave the process-wide table in the correct state


def test_the_broken_registry_really_breaks_a_plain_guess(broken_registry):
    assert mimetypes.guess_type("a.css")[0] == "application/x-css"      # guards the test itself


@pytest.mark.parametrize("name,expected", [
    ("index-abc123.css", "text/css"),
    ("index-abc123.js", "text/javascript"),
    ("logo-abc123.svg", "image/svg+xml"),
])
def test_assets_get_the_right_type_despite_a_broken_registry(dist, broken_registry, name, expected):
    with TestClient(create_app(frontend_dist=dist)) as c:
        r = c.get(f"/assets/{name}")
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] == expected
    assert r.headers["x-content-type-options"] == "nosniff"


def test_plain_file_fallback_path_is_pinned_too(dist, broken_registry):
    with TestClient(create_app(frontend_dist=dist)) as c:
        r = c.get("/robots.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")


def test_pinning_is_idempotent_and_covers_what_vite_emits():
    spa._pin_mime_types()
    spa._pin_mime_types()
    for ext in (".css", ".js", ".svg", ".woff2", ".png", ".ico"):
        assert mimetypes.guess_type("x" + ext)[0] == spa._PINNED_MIME_TYPES[ext]
