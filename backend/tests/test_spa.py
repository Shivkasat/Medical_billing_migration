"""Step 10a — FastAPI serves the React build (`frontend/dist`) + the tightened CSP."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def dist(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root>SHELL</div>", encoding="utf-8")
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "robots.txt").write_text("User-agent: *", encoding="utf-8")
    secret = tmp_path.parent / "outside-secret.txt"
    secret.write_text("TOP SECRET", encoding="utf-8")
    return tmp_path


@pytest.fixture()
def spa(dist):
    with TestClient(create_app(frontend_dist=dist)) as c:
        yield c


def test_root_and_client_routes_get_the_shell(spa):
    for path in ("/", "/login", "/billing", "/superadmin/clients/3", "/sales/dashboard", "/sales/clients/1/credentials"):
        r = spa.get(path)
        assert r.status_code == 200, path
        assert "SHELL" in r.text, path
        assert r.headers["cache-control"] == "no-cache"
        assert r.headers["content-type"].startswith("text/html")


def test_head_gets_the_shell_too(spa):
    assert spa.head("/billing").status_code == 200


def test_hashed_assets_are_cached_for_good(spa):
    r = spa.get("/assets/app-abc123.js")
    assert r.status_code == 200 and "console.log" in r.text
    assert "immutable" in r.headers["cache-control"]


def test_missing_asset_or_file_is_a_real_404(spa):
    for path in ("/assets/nope.js", "/favicon.ico", "/x/y/foo.map"):
        r = spa.get(path)
        assert r.status_code == 404, path
        assert r.json()["success"] is False


def test_plain_file_in_dist_is_served(spa):
    r = spa.get("/robots.txt")
    assert r.status_code == 200 and r.text.startswith("User-agent")


def test_api_misses_keep_the_json_contract(spa):
    for path in ("/api/nope", "/api/sales-exec/nope", "/api", "/healthz/x"):
        r = spa.get(path)
        assert r.status_code == 404, path
        assert r.json()["success"] is False and "SHELL" not in r.text, path


def test_unknown_post_is_not_turned_into_the_shell(spa):
    r = spa.post("/billing", json={})
    assert r.status_code in (404, 405)
    assert "SHELL" not in r.text


def test_api_and_health_still_work(spa):
    assert spa.get("/healthz").json() == {"status": "ok"}
    assert spa.get("/api/sales-exec/me").status_code == 403


def test_path_traversal_does_not_leak_files(spa, dist):
    for path in ("/../outside-secret.txt", "/%2e%2e/outside-secret.txt", "/assets/../../outside-secret.txt",
                 "/..%2foutside-secret.txt", "/assets/%2e%2e/%2e%2e/outside-secret.txt"):
        r = spa.get(path)
        assert "TOP SECRET" not in r.text, path


def test_directory_path_gets_the_shell_not_a_listing(spa):
    r = spa.get("/assets")
    assert "app-abc123" not in r.text   # no directory listing


def test_no_build_means_api_only(tmp_path):
    with TestClient(create_app(frontend_dist=tmp_path / "missing")) as c:   # no index.html there
        r = c.get("/login")
        assert r.status_code == 404 and r.json()["success"] is False


def test_csp_has_no_unsafe_inline_for_the_app(spa):
    csp = spa.get("/billing").headers["content-security-policy"]
    script = next(p for p in csp.split("; ") if p.startswith("script-src"))
    style = next(p for p in csp.split("; ") if p.startswith("style-src"))
    assert "unsafe-inline" not in script and "unsafe-inline" not in style
    assert "wasm-unsafe-eval" in script   # Tesseract.js (OCR, deferred) — kept on purpose
    assert "frame-ancestors 'none'" in csp
    assert "unsafe-inline" not in spa.get("/api/nope").headers["content-security-policy"]


def test_swagger_docs_keep_the_loose_csp_in_dev(spa):
    r = spa.get("/api/docs")
    assert r.status_code == 200
    assert "unsafe-inline" in r.headers["content-security-policy"]
