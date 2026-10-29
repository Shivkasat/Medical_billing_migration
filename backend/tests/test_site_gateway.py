"""
Custom Website Manager release 1 - the serving path (core/site_gateway.py): tenant isolation, /api and /healthz precedence, the built-in
storefront as fallback, security headers, path safety, forwarded-host spoofing, CSRF on the page's API calls, verify probe.
Public requests use absolute URLs (http://shop1.lvh.me/...) so the Host header selects the shop, like test_storefront.py.
"""
import dataclasses
import http.server
import json
import threading

import pytest
from fastapi.testclient import TestClient

from app.config import settings as real_settings
from app.core import site_gateway, website_verify
from app.main import create_app
from app.models.storefront import StorefrontConfig, StorefrontDomain
from app.models.website_publish import WebsitePublication
from tests.test_storefront import live, shops  # noqa: F401  (fixtures: three published shops shop1..shop3 on *.lvh.me)
from tests.website_helpers import Api, INLINE_BOOT, admin, body_text, serving, site_zip, web  # noqa: F401

BUILTIN = "BUILTIN-SHELL"


@pytest.fixture()
def builtin(tmp_path):
    """A fresh app (same middleware as production) with a fake built-in React build: this is what a host WITHOUT a custom site shows."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(f"<!doctype html><html><body>{BUILTIN}</body></html>")
    (dist / "assets" / "builtin-12345678.js").write_text("// built-in bundle")
    with TestClient(create_app(frontend_dist=dist)) as c:
        yield c


def sa(admin, shops, slug):
    return Api(admin, shops[slug].client.id)


@pytest.fixture()
def two_sites(admin, live, serving, db):
    """shop1 -> custom site A (published), shop2 -> custom site B (published), shop3 -> no custom site."""
    api1, api2 = sa(admin, live, "shop1"), sa(admin, live, "shop2")
    v1, v2 = api1.ready_version(marker="A"), api2.ready_version(marker="B")
    assert api1.publish(v1, None).status_code == 200 and api2.publish(v2, None).status_code == 200
    return {"shop1": (api1, v1), "shop2": (api2, v2)}


def get(c, host, path="/", **kw):
    return c.get(f"http://{host}.lvh.me{path}", **kw)


# ── host -> correct tenant ─────────────────────────────────────────────────────────────────────

def test_each_host_serves_its_own_tenants_site(two_sites, builtin):
    r1, r2, r3 = get(builtin, "shop1"), get(builtin, "shop2"), get(builtin, "shop3")
    assert "SITE-A" in r1.text and "SITE-B" in r2.text and BUILTIN in r3.text       # shop3 has no custom site -> built-in app
    assert "SITE-B" not in r1.text and "SITE-A" not in r2.text
    assert r1.headers["x-site-version"].startswith("v1-") and "x-site-version" not in r3.headers
    assert r1.headers["content-type"].startswith("text/html")


def test_the_same_asset_path_resolves_per_host_and_beats_the_builtin_assets_mount(two_sites, builtin):
    assert "A */" in get(builtin, "shop1", "/assets/app-abcdef12.js").text and "B */" in get(builtin, "shop2", "/assets/app-abcdef12.js").text
    assert get(builtin, "shop1", "/assets/app-abcdef12.js").headers["content-type"].startswith("text/javascript")
    # a host without a custom site still gets the built-in bundle; a custom host never leaks it
    assert get(builtin, "shop3", "/assets/builtin-12345678.js").text == "// built-in bundle"
    assert get(builtin, "shop1", "/assets/builtin-12345678.js").status_code == 404


def test_unknown_pending_disabled_suspended_and_unpublished_hosts_fall_back(two_sites, live, builtin, db):
    assert BUILTIN in builtin.get("http://evil.example.com/").text                       # not a shop host at all
    assert BUILTIN in builtin.get("http://localhost/").text
    dom = db.query(StorefrontDomain).filter_by(hostname="shop1.lvh.me").one()
    for status in ("pending", "disabled"):
        dom.status = status
        db.commit()
        assert BUILTIN in get(builtin, "shop1").text, status
    dom.status = "active"
    cfg = db.query(StorefrontConfig).filter_by(client_id=live["shop1"].client.id).one()
    cfg.status = "unpublished"
    db.commit()
    assert BUILTIN in get(builtin, "shop1").text                                          # shop not public -> built-in handling
    cfg.status = "published"
    live["shop1"].client.status = "suspended"
    db.merge(live["shop1"].client)
    db.commit()
    assert BUILTIN in get(builtin, "shop1").text
    live["shop1"].client.status = "active"
    db.merge(live["shop1"].client)
    db.commit()
    assert "SITE-A" in get(builtin, "shop1").text                                         # everything restored -> the site is back


def test_a_publication_pointing_at_another_tenants_version_is_never_served(two_sites, builtin, db):
    """Even if a row were tampered with directly in the database, shop1's host cannot serve shop2's files."""
    _, v2 = two_sites["shop2"]
    pub = db.query(WebsitePublication).filter_by(client_id=two_sites["shop1"][0].cid).one()
    pub.version_id = v2
    db.commit()
    r = get(builtin, "shop1")
    assert "SITE-B" not in r.text and BUILTIN in r.text and "x-site-version" not in r.headers


# ── /api and /healthz keep working ─────────────────────────────────────────────────────────────

def test_api_and_healthz_are_never_answered_by_the_custom_site(two_sites, builtin):
    h = get(builtin, "shop1", "/healthz")
    assert h.status_code == 200 and h.json() == {"status": "ok"} and "x-site-version" not in h.headers
    home = get(builtin, "shop1", "/api/storefront/public/home")
    assert home.status_code == 200 and home.json()["success"] is True and "x-site-version" not in home.headers
    miss = get(builtin, "shop1", "/api/does-not-exist")
    assert miss.status_code == 404 and miss.json()["success"] is False                    # the JSON error contract, not the site
    leak = get(builtin, "shop1", "/api/leak.json")                                        # a FILE named api/leak.json in the ZIP is unreachable
    assert leak.status_code == 404 and leak.json()["success"] is False
    # tenant resolution of the API still comes from the host
    assert get(builtin, "shop2", "/api/storefront/public/home").json()["store"]["store_name"] != home.json()["store"]["store_name"]


def test_non_get_methods_and_api_posts_pass_through(two_sites, builtin, live):
    s = live["shop1"]
    r = builtin.post(f"http://shop1.lvh.me/api/storefront/public/cart/quote",
                     json={"items": [{"product_id": s.product.id, "quantity": 2}], "fulfilment_type": "pickup"})
    assert r.status_code == 200 and r.json()["success"] is True
    assert builtin.post("http://shop1.lvh.me/", json={}).status_code in (404, 405)       # POST to a page is not the gateway's business


# ── routing inside the site ────────────────────────────────────────────────────────────────────

def test_spa_routes_fall_back_to_index_but_missing_files_are_404(two_sites, builtin):
    deep = get(builtin, "shop1", "/catalog/some/route")
    assert deep.status_code == 200 and "SITE-A" in deep.text and "x-site-version" in deep.headers
    assert get(builtin, "shop1", "/product/5").status_code == 200
    for path in ("/missing.js", "/assets/nope-12345678.css", "/_next/static/chunks/x", "/favicon.ico"):
        r = get(builtin, "shop1", path)
        assert r.status_code == 404 and "SITE-A" not in r.text and "x-site-version" in r.headers, path
    assert get(builtin, "shop1", "/robots.txt").text == "User-agent: *"
    # source, source maps and docs from the ZIP are not servable (they were never stored)
    for path in ("/README.md", "/src/main.ts", "/assets/app-abcdef12.js.map"):
        r = get(builtin, "shop1", path)
        assert r.status_code == 404 and "not served" not in r.text, path


# ── headers, caching, content types ────────────────────────────────────────────────────────────

def test_security_headers_csp_hashes_and_no_cookies(two_sites, builtin):
    r = get(builtin, "shop1")
    csp = r.headers["content-security-policy"]
    assert "script-src 'self' 'sha256-" in csp and "'unsafe-inline'" not in csp and "'unsafe-eval'" not in csp
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp and "connect-src 'self'" in csp
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-cache" and r.headers["vary"] == "Host"
    assert "set-cookie" not in r.headers                                                  # static files set no cookies
    js = get(builtin, "shop1", "/assets/app-abcdef12.js")
    assert js.headers["cache-control"] == "public, max-age=31536000, immutable"           # content-hashed file name
    assert get(builtin, "shop1", "/assets/site.css").headers["cache-control"] == "no-cache"
    svg = get(builtin, "shop1", "/assets/icon.svg")
    assert svg.headers["content-type"].startswith("image/svg+xml") and "sandbox" in svg.headers["content-security-policy"]
    # the hash in the CSP is exactly the hash of the inline script in the served HTML
    import base64, hashlib
    expect = "sha256-" + base64.b64encode(hashlib.sha256(INLINE_BOOT.encode()).digest()).decode()
    assert f"'{expect}'" in csp


def test_next_static_chunks_are_cached_immutably_but_html_and_json_are_revalidated(admin, live, serving, builtin):
    api = sa(admin, live, "shop1")
    extra = {"_next/static/chunks/0abc123def456.js": "// chunk", "_next/static/BUILDID/_buildManifest.js": "// m", "data.json": "{}", "index.txt": "rsc"}
    vid = api.ready_version(raw=site_zip("N", extra))
    assert api.publish(vid, None).status_code == 200
    for path in ("/_next/static/chunks/0abc123def456.js", "/_next/static/BUILDID/_buildManifest.js"):
        assert "immutable" in get(builtin, "shop1", path).headers["cache-control"], path        # name has no '-' before the hash: still immutable
    for path in ("/", "/data.json", "/index.txt", "/robots.txt", "/assets/site.css"):
        assert get(builtin, "shop1", path).headers["cache-control"] == "no-cache", path


def test_conditional_get_and_head(two_sites, builtin):
    r = get(builtin, "shop1", "/assets/site.css")
    etag = r.headers["etag"]
    again = get(builtin, "shop1", "/assets/site.css", headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b"" and again.headers["etag"] == etag
    assert get(builtin, "shop1", "/assets/site.css", headers={"If-None-Match": '"other"'}).status_code == 200
    h = builtin.head("http://shop1.lvh.me/assets/site.css")
    assert h.status_code == 200 and h.content == b"" and h.headers["content-length"] == str(len(r.content))


def test_rollback_changes_the_etag_so_browsers_do_not_keep_the_old_page(two_sites, builtin, admin, live, db):
    api, v1 = two_sites["shop1"]
    v2 = api.ready_version(marker="A2")
    old = get(builtin, "shop1")
    assert api.publish(v2, v1).status_code == 200
    new = get(builtin, "shop1")
    assert "SITE-A2" in new.text and new.headers["etag"] != old.headers["etag"] and new.headers["x-site-version"].startswith("v2-")
    assert get(builtin, "shop1", headers={"If-None-Match": old.headers["etag"]}).status_code == 200


# ── forwarded host and path safety ─────────────────────────────────────────────────────────────

def test_x_forwarded_host_is_not_trusted(two_sites, builtin, monkeypatch):
    spoof = {"X-Forwarded-Host": "shop2.lvh.me"}
    assert "SITE-A" in get(builtin, "shop1", headers=spoof).text                          # default: header ignored
    assert BUILTIN in builtin.get("http://shop3.lvh.me/", headers={"X-Forwarded-Host": "shop1.lvh.me"}).text
    from app.core import storefront_host
    monkeypatch.setattr(storefront_host, "settings", dataclasses.replace(real_settings, storefront_trust_forwarded_host=True))
    # trust switched on, but the direct peer (the test client) is not in the trusted-proxy list -> still ignored
    assert "SITE-A" in get(builtin, "shop1", headers=spoof).text


@pytest.mark.parametrize("path", ["/%2e%2e/%2e%2e/etc/passwd", "/assets/..%2f..%2fsecret", "/a%00b.js", "/assets%5C..%5Capp.js", "/%2e/x.js", "/assets/%00"])
def test_path_traversal_and_control_characters_never_reach_a_file(two_sites, builtin, path):
    r = builtin.get(f"http://shop1.lvh.me{path}")
    assert r.status_code == 404 and "SITE-A" not in r.text and "root:" not in r.text and r.headers["x-site-version"]


# ── fallback ───────────────────────────────────────────────────────────────────────────────────

def test_kill_switch_and_default_off_keep_the_builtin_storefront(two_sites, builtin, monkeypatch):
    monkeypatch.setattr(site_gateway, "settings", dataclasses.replace(real_settings, website_serving_enabled=False))
    r = get(builtin, "shop1")
    assert BUILTIN in r.text and "x-site-version" not in r.headers
    assert real_settings.website_serving_enabled is False                                 # the shipped default


def test_unpublish_and_failed_or_missing_builds_fall_back(two_sites, builtin, db):
    from app.models.website_publish import WebsiteBuild
    api, v1 = two_sites["shop1"]
    assert "SITE-A" in get(builtin, "shop1").text
    b = db.query(WebsiteBuild).filter_by(version_id=v1).one()
    b.status = "failed"
    db.commit()
    assert BUILTIN in get(builtin, "shop1").text                                          # not ready -> never served
    b.status = "ready"
    db.commit()
    assert "SITE-A" in get(builtin, "shop1").text
    assert api.unpublish(v1).status_code == 200
    assert BUILTIN in get(builtin, "shop1").text and "SITE-B" in get(builtin, "shop2").text      # only shop1 changed


def test_a_gateway_error_falls_back_to_the_builtin_app(two_sites, builtin, monkeypatch):
    monkeypatch.setattr(site_gateway, "resolve_site", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))
    assert BUILTIN in get(builtin, "shop1").text
    assert get(builtin, "shop1", "/healthz").json() == {"status": "ok"}


def test_selecting_a_version_does_not_change_what_customers_see(admin, live, serving, builtin):
    api = sa(admin, live, "shop1")
    vid = api.ready_version(marker="A")
    assert admin.post(f"{api.base}/versions/{vid}/select").status_code == 200
    assert BUILTIN in get(builtin, "shop1").text                                           # selected != published


def test_host_cache_is_short_lived_and_invalidated_on_publish(admin, live, monkeypatch, builtin):
    from app.routers import website_manager, website_publish
    from app.core import website_build
    cached = dataclasses.replace(real_settings, website_serving_enabled=True, website_host_cache_seconds=60.0)
    for mod in (site_gateway, website_build, website_manager, website_publish):
        monkeypatch.setattr(mod, "settings", cached)
    site_gateway.invalidate_cache()
    api = sa(admin, live, "shop1")
    vid = api.ready_version(marker="A")
    assert BUILTIN in get(builtin, "shop1").text                    # negative result is now cached for this host
    assert api.publish(vid, None).status_code == 200                # publish invalidates the cache in this process
    assert "SITE-A" in get(builtin, "shop1").text
    site_gateway.invalidate_cache()


# ── the page's own API calls: CSRF + tenant ────────────────────────────────────────────────────

def test_csrf_works_for_the_custom_sites_api_calls(two_sites, live, monkeypatch):
    from app.core import csrf
    monkeypatch.setattr(csrf, "settings", dataclasses.replace(real_settings, csrf_enabled=True))
    app = create_app()
    s = live["shop1"]
    body = {"items": [{"product_id": s.product.id, "quantity": 1}], "fulfilment_type": "pickup"}
    with TestClient(app) as c:
        assert "SITE-A" in c.get("http://shop1.lvh.me/").text
        no_token = c.post("http://shop1.lvh.me/api/storefront/public/cart/quote", json=body)
        assert no_token.status_code == 400 and "security token" in no_token.json()["error"]
        c.get("http://shop1.lvh.me/healthz")                                                # what the storefront does to obtain the cookie
        token = c.cookies.get("csrf_token", domain="shop1.lvh.me")
        assert token
        ok = c.post("http://shop1.lvh.me/api/storefront/public/cart/quote", json=body, headers={"X-CSRF-Token": token})
        assert ok.status_code == 200 and ok.json()["success"] is True
        # the token is a double-submit pair: a different header value is refused
        bad = c.post("http://shop1.lvh.me/api/storefront/public/cart/quote", json=body, headers={"X-CSRF-Token": "x.y"})
        assert bad.status_code == 400


# ── verify (the real-path probe) ───────────────────────────────────────────────────────────────

def test_verify_records_a_successful_probe_and_publish_resets_it(two_sites, admin, monkeypatch):
    from app.routers import website_publish
    api, v1 = two_sites["shop1"]
    seen = {}

    def fake_probe(base, host, prefix, csrf):
        seen.update(base=base, host=host, prefix=prefix)
        return website_verify.ProbeResult([website_verify.Check("site", True)])

    monkeypatch.setattr(website_publish.website_verify, "probe", fake_probe)
    monkeypatch.setattr(website_publish, "settings", dataclasses.replace(real_settings, website_serving_enabled=True, website_verify_base_url="http://127.0.0.1:9"))
    assert api.state()["publication"]["verified"] is False
    r = admin.post(f"{api.base}/verify")
    assert r.status_code == 200 and r.json()["verified"] is True and seen["host"] == "shop1.lvh.me" and seen["base"] == "http://127.0.0.1:9"
    assert seen["prefix"].startswith("v1-")
    assert api.state()["publication"]["verified"] is True
    v2 = api.ready_version(marker="A2")
    api.publish(v2, v1)
    assert api.state()["publication"]["verified"] is False                                   # a new publication must be verified again


def test_verify_failure_is_reported_and_never_marks_verified(two_sites, admin, monkeypatch):
    from app.routers import website_publish
    api, _ = two_sites["shop1"]
    monkeypatch.setattr(website_publish.website_verify, "probe", lambda *a: website_verify.ProbeResult([website_verify.Check("site", False, "x")]))
    monkeypatch.setattr(website_publish, "settings", dataclasses.replace(real_settings, website_verify_base_url="http://127.0.0.1:9"))
    r = admin.post(f"{api.base}/verify")
    assert r.status_code == 200 and r.json()["verified"] is False
    st = api.state()
    assert st["publication"]["verified"] is False and st["history"][0]["action"] == "verify_failed"


def test_verify_rules(two_sites, admin, live, monkeypatch):
    from app.routers import website_publish
    api, _ = two_sites["shop1"]
    assert admin.post(f"{api.base}/verify?hostname=shop2.lvh.me").status_code == 400         # another client's host
    assert admin.post(f"{sa(admin, live, 'shop3').base}/verify").status_code == 409          # nothing published for shop3
    monkeypatch.setattr("socket.getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 0))])
    r = admin.post(f"{api.base}/verify")                                                      # no override: loopback target is refused
    assert r.status_code == 400 and "private" in r.json()["error"]


class _FakeSite(http.server.BaseHTTPRequestHandler):
    serve_site = True

    def log_message(self, *a):
        pass

    def do_GET(self):
        host_ok = self.headers.get("Host") == "shop.test"
        site = self.serve_site and host_ok
        path = self.path
        status, ctype, body, extra = 200, "text/html", b"<html>x</html>", {}
        if path.startswith("/healthz"):
            ctype, body, extra = "application/json", b'{"status": "ok"}', {"Set-Cookie": "csrf_token=abc.def; Path=/"}
        elif path.startswith("/api/"):
            ctype, body = "application/json", b'{"success": true, "kind": "storefront"}'
        elif path.startswith("/_next/"):
            status = 404
        if site and not path.startswith(("/healthz", "/api/")):
            extra["X-Site-Version"] = "v3-abcdef123456"
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)


def _serve(handler):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_probe_passes_against_a_correct_server_and_fails_when_the_builtin_app_answers():
    srv = _serve(_FakeSite)
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        ok = website_verify.probe(base, "shop.test", "v3-abcdef123456")
        assert ok.ok, ok.as_dict()
        assert {c.name for c in ok.checks} == {"site", "spa_fallback", "missing_file", "health", "csrf_cookie", "api", "forwarded_host"}
        wrong_version = website_verify.probe(base, "shop.test", "v9-")
        assert not wrong_version.ok and not next(c for c in wrong_version.checks if c.name == "site").ok
        other_host = website_verify.probe(base, "other.test", "v3-abcdef123456")             # the built-in app would answer: no X-Site-Version
        assert not other_host.ok
    finally:
        srv.shutdown()
    dead = website_verify.probe("http://127.0.0.1:1", "shop.test", "v3-")                    # connection refused is a failed check, not a crash
    assert not dead.ok and all("request failed" in c.detail for c in dead.checks)
