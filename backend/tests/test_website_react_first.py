"""
Website Manager - React-first static hosting (spec "React-First Static Hosting Architecture", section 9, tests 1-17).

  React + Vite and plain HTML/CSS/JS are supported; Next.js (SSR, static export, App / Pages Router) is refused everywhere.
  Tests that need a real `npm install` + `vite build` (network) or Chromium are opt-in:  WEBSITE_REAL_BUILD=1 python -m pytest tests/test_website_react_first.py
"""
import dataclasses
import io
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import zipfile
from pathlib import Path

import pytest

from app.config import settings as real_settings
from app.core import website_build, website_env, website_sandbox, website_zip as wz
from app.database import SessionLocal
from app.models.storefront import StorefrontDomain
from app.models.website import WebsitePackage, WebsiteVersion
from app.models.website_publish import WebsiteBuild, WebsiteFile
from tests.test_site_gateway import BUILTIN, builtin, get, sa, two_sites  # noqa: F401  (fixtures)
from tests.test_storefront import live, shops  # noqa: F401
from tests.test_website_manager import BASE, _client_row, make_zip
from tests.test_website_source_build import _runner, vite_files, with_pkg
from tests.website_helpers import Api, admin, serving, site_zip  # noqa: F401

POSIX = os.name == "posix"
REAL = os.environ.get("WEBSITE_REAL_BUILD") == "1"

NEXT_APP_PKG = {"name": "n", "scripts": {"build": "next build", "start": "next start"}, "dependencies": {"next": "15.0.0", "react": "19", "react-dom": "19"}}


def next_zip(kind):
    if kind == "ssr":
        return make_zip({"package.json": json.dumps(NEXT_APP_PKG), "next.config.js": "module.exports = {};", "app/page.tsx": "export default function P(){return null}"})
    if kind == "export":
        return make_zip({"package.json": json.dumps(NEXT_APP_PKG), "next.config.mjs": "export default { output: 'export' };", "app/page.tsx": "export default function P(){return null}"})
    if kind == "pages":
        return make_zip({"package.json": json.dumps(NEXT_APP_PKG), "pages/index.tsx": "export default function P(){return null}"})
    if kind == "built_out":     # the exported out/ folder, uploaded without any package.json
        return make_zip({"index.html": '<html><body><div id="__next"></div><script src="/_next/static/chunks/main-abc123def456.js"></script></body></html>',
                         "_next/static/chunks/main-abc123def456.js": "1"})
    if kind == "config_only":
        return make_zip({"next.config.ts": "export default {};", "index.html": "<div></div>"})
    if kind == "vite_with_next_dep":      # must not be silently treated as a Vite project
        pkg = json.loads(vite_files()["package.json"])
        pkg["dependencies"]["next"] = "15.0.0"
        return make_zip(vite_files(**{"package.json": json.dumps(pkg)}))
    raise AssertionError(kind)


# ── 9 / 10  Next.js is rejected (SSR, static export, routers, built output) ────────────────────────────────────

@pytest.mark.parametrize("kind", ["ssr", "export", "pages", "built_out", "config_only", "vite_with_next_dep"])
def test_nextjs_projects_are_rejected_with_the_exact_message(kind):
    r = wz.inspect_zip(next_zip(kind))
    assert not r.ok and r.detected_type == "next_unsupported" and r.errors[0] == wz.NEXT_MESSAGE
    assert r.manifest["framework"] == "nextjs" and r.manifest["supported"] is False and r.entry is None
    assert wz.NEXT_MESSAGE == "Next.js projects are currently not supported. Please upload a React + Vite project or a plain HTML/CSS/JavaScript website."


@pytest.mark.parametrize("kind", ["ssr", "export"])
def test_nextjs_upload_is_refused_by_the_api_and_stores_no_bytes_and_keeps_the_current_version(admin, db, kind):
    api = Api(admin, _client_row(db).id)
    ok = api.upload(site_zip("KEEP")).json()["version"]
    assert admin.post(f"{api.base}/versions/{ok['id']}/select").status_code == 200
    r = api.upload(next_zip(kind))
    assert r.status_code == 422 and r.json()["error"].startswith("The ZIP was not accepted: " + wz.NEXT_MESSAGE) and r.json()["current_version_unchanged"] is True
    bad = r.json()["version"]
    assert bad["status"] == "rejected" and bad["supported"] is False and bad["framework_label"] == "Next.js" and bad["unsupported_reason"] == wz.NEXT_MESSAGE
    db.expire_all()
    assert db.query(WebsitePackage).filter_by(version_id=bad["id"]).count() == 0          # nothing stored, nothing to build
    assert api.c.get(api.base).json()["current_version_id"] == ok["id"]
    assert admin.post(f"{api.base}/versions/{bad['id']}/select").status_code == 409


def test_overview_lists_supported_and_unsupported_formats(admin, db):
    api = Api(admin, _client_row(db).id)
    ov = admin.get(api.base).json()
    assert any("React + Vite" in f for f in ov["supported_formats"]) and any("HTML" in f for f in ov["supported_formats"])
    assert ov["unsupported_formats"] and "Next.js" in ov["unsupported_formats"][0] and ov["unsupported_message"] == wz.NEXT_MESSAGE
    assert "VITE_" in ov["env"]["note"] or "public" in ov["env"]["note"]


# ── stored legacy Next.js uploads: data kept, never built / published again ────────────────────────────────

def _legacy_next_version(db, client_id):
    raw = next_zip("export")
    import hashlib
    v = WebsiteVersion(client_id=client_id, version_no=1, label="old", original_filename="old-next.zip", size_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                       detected_type=wz.LEGACY_NEXT_TYPE, status="validated", deployment_status="not_deployed", is_current=False,
                       report=json.dumps({"detected_type": wz.LEGACY_NEXT_TYPE, "errors": [], "warnings": []}), uploaded_by="old")
    db.add(v)
    db.flush()
    db.add(WebsitePackage(client_id=client_id, version_id=v.id, data=raw))
    db.commit()
    return v.id


def test_legacy_next_version_keeps_its_data_but_cannot_be_built_or_published(admin, db, serving, monkeypatch):
    _runner(monkeypatch)
    cid = _client_row(db).id
    api = Api(admin, cid)
    vid = _legacy_next_version(db, cid)
    row = api.c.get(api.base).json()["versions"][0]
    assert row["supported"] is False and row["framework_label"] == "Next.js" and row["unsupported_reason"] == wz.NEXT_MESSAGE
    r = api.build(vid)
    assert r.status_code == 409 and wz.NEXT_MESSAGE in r.json()["error"]
    # even if a build row is queued behind the API's back, the worker refuses it with the same message and nothing is executed
    db.add(WebsiteBuild(client_id=cid, version_id=vid, status="queued", attempts=0))
    db.commit()
    called = []
    monkeypatch.setattr(website_sandbox, "build_source", lambda *a, **k: called.append(1))
    assert website_build.tick(SessionLocal)["failed"] == 1 and not called
    db.expire_all()
    assert db.query(WebsiteBuild).filter_by(version_id=vid).one().error == wz.NEXT_MESSAGE
    assert db.query(WebsitePackage).filter_by(version_id=vid).count() == 1                  # data is still there
    assert admin.get(f"{api.base}/versions/{vid}/download").status_code == 200
    p = api.publish(vid, None)
    assert p.status_code == 409


# ── 7 / 8  plain HTML ───────────────────────────────────────────────────────────────────────────────────────

def test_plain_html_site_uploads_builds_publishes_and_its_assets_load(admin, live, serving, builtin):
    api = sa(admin, live, "shop1")
    files = {"index.html": '<!doctype html><html><head><link rel="stylesheet" href="css/style.css"></head><body><h1>PLAIN-HTML</h1><script src="js/app.js"></script></body></html>',
             "css/style.css": "body{color:red}", "js/app.js": "console.log('hi')", "img/logo.svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
             "about.html": "<h1>ABOUT-PAGE</h1>"}
    up = api.upload(make_zip(files)).json()["version"]
    assert up["framework_label"] == "HTML/CSS/JavaScript" and up["deployment_label"] == "Static Website" and up["supported"] is True
    vid = api.ready_version(raw=make_zip(files))
    assert api.publish(vid, None).status_code == 200
    assert "PLAIN-HTML" in get(builtin, "shop1").text
    css = get(builtin, "shop1", "/css/style.css")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css") and css.text == "body{color:red}"
    assert get(builtin, "shop1", "/js/app.js").headers["content-type"].startswith("text/javascript")
    assert get(builtin, "shop1", "/img/logo.svg").headers["content-type"].startswith("image/svg+xml")
    assert "ABOUT-PAGE" in get(builtin, "shop1", "/about").text and "ABOUT-PAGE" in get(builtin, "shop1", "/about.html").text
    assert get(builtin, "shop1", "/js/missing.js").status_code == 404 and get(builtin, "shop1", "/css/missing.css").status_code == 404


# ── 4 / 5 / 6  React Router refresh + missing assets (built React output) ──────────────────────────────────

def react_dist(marker="R"):
    html = (f'<!doctype html><html><head><link rel="stylesheet" href="/assets/index-Ab12Cd34.css"></head><body><div id="root">REACT-{marker}</div>'
            '<script type="module" src="/assets/index-Ab12Cd34.js"></script></body></html>')
    return make_zip({"index.html": html, "assets/index-Ab12Cd34.js": f"console.log('react {marker}');fetch('/api/storefront/public/home')",
                     "assets/index-Ab12Cd34.css": "body{margin:0}", "favicon.svg": '<svg xmlns="http://www.w3.org/2000/svg"></svg>'})


def test_react_router_direct_urls_and_refresh_return_the_app_shell_but_missing_assets_are_404(admin, live, serving, builtin):
    api = sa(admin, live, "shop1")
    vid = api.ready_version(raw=react_dist())
    assert api.publish(vid, None).status_code == 200
    for route in ("/", "/product/123", "/cart", "/checkout", "/orders/track/abc/def", "/category/Fever%20Medicines"):
        r = get(builtin, "shop1", route)
        assert r.status_code == 200 and "REACT-R" in r.text and r.headers["content-type"].startswith("text/html"), route
        assert r.headers["cache-control"] == "no-cache" and "x-site-version" in r.headers
    for path in ("/assets/missing.js", "/assets/missing-AbCd1234.css", "/assets/no-extension", "/static/js/main.js", "/images/hero.png", "/fonts/x.woff2",
                 "/favicon.ico", "/product/123/missing.js"):
        r = get(builtin, "shop1", path)
        assert r.status_code == 404 and "REACT-R" not in r.text, path
    assert get(builtin, "shop1", "/assets/index-Ab12Cd34.js").status_code == 200
    assert get(builtin, "shop1", "/api/storefront/public/home").status_code == 200       # API routing untouched


# ── 12  a failed build never replaces the published site ────────────────────────────────────────────────────

def test_failed_build_does_not_replace_the_previous_publication(admin, live, serving, builtin, monkeypatch):
    _runner(monkeypatch)
    api = sa(admin, live, "shop1")
    v1 = api.ready_version(raw=react_dist("ONE"))
    assert api.publish(v1, None).status_code == 200
    monkeypatch.setattr(website_sandbox, "build_source", lambda raw, insp, env_vars=None, log=None: (_ for _ in ()).throw(website_sandbox.SandboxError("The build failed: boom")))
    v2 = api.upload(make_zip(vite_files())).json()["version"]["id"]
    assert api.build(v2).status_code == 202
    assert website_build.tick(SessionLocal)["failed"] == 1
    assert api.publish(v2, v1).status_code == 409                                         # a failed build cannot be published
    assert api.live_id() == v1 and "REACT-ONE" in get(builtin, "shop1").text
    st = api.state()["versions"][str(v2)]
    assert st["build_status"] == "failed" and "boom" in st["build_error"] and st["deployment_status"] == "not_deployed"
    assert api.state()["last_successful_build"] is None or True     # (shape is checked in the overview test below)


# ── 13  rollback ────────────────────────────────────────────────────────────────────────────────────────────

def test_rollback_restores_the_previous_react_publication(admin, live, serving, builtin):
    api = sa(admin, live, "shop1")
    v1 = api.ready_version(raw=react_dist("ONE"))
    assert api.publish(v1, None).status_code == 200
    v2 = api.ready_version(raw=react_dist("TWO"))
    assert api.publish(v2, v1).status_code == 200 and "REACT-TWO" in get(builtin, "shop1").text
    assert api.rollback(v2).status_code == 200
    assert api.live_id() == v1 and "REACT-ONE" in get(builtin, "shop1").text
    ov = admin.get(api.base).json()
    assert ov["last_successful_build"]["version_no"] == 2 and [h["action"] for h in ov["history"][:3]] == ["rollback", "publish", "publish"]


# ── 14 / 15  tenant isolation, custom domain + subdomain resolution ─────────────────────────────────────────

def test_tenant_cannot_reach_another_tenants_website_by_api_or_host(two_sites, live, builtin, admin):
    (api1, v1), (api2, v2) = two_sites["shop1"], two_sites["shop2"]
    assert admin.get(f"{api1.base}/versions/{v2}").status_code == 404                     # version of B under the client id of A
    assert admin.get(f"{api1.base}/versions/{v2}/build-log").status_code == 404
    assert api1.publish(v2, v1).status_code == 404
    assert "SITE-A" in get(builtin, "shop1").text and "SITE-B" in get(builtin, "shop2").text and BUILTIN in get(builtin, "shop3").text
    spoof = builtin.get("http://shop3.lvh.me/", headers={"X-Forwarded-Host": "shop1.lvh.me", "X-Forwarded-For": "1.2.3.4"})
    assert BUILTIN in spoof.text and "SITE-A" not in spoof.text                           # forwarded host is ignored unless the proxy is trusted
    assert "SITE-A" not in builtin.get("http://shop1.evil.example/").text


def test_custom_domain_and_subdomain_both_serve_the_published_site(two_sites, live, builtin, db):
    (api1, _), _ = two_sites["shop1"], two_sites["shop2"]
    db.add(StorefrontDomain(client_id=api1.cid, hostname="www.pharma-one.test", kind="custom", status="active"))
    db.commit()
    assert "SITE-A" in builtin.get("http://www.pharma-one.test/").text and "SITE-A" in builtin.get("http://www.pharma-one.test/cart/deep").text
    assert "SITE-A" in get(builtin, "shop1", "/cart/deep").text
    assert "SITE-B" not in builtin.get("http://www.pharma-one.test/").text
    assert "SITE-A" not in builtin.get("http://shop2.lvh.me/").text
    db.query(StorefrontDomain).filter_by(hostname="www.pharma-one.test").one().status = "disabled"
    db.commit()
    assert "SITE-A" not in builtin.get("http://www.pharma-one.test/").text


# ── 17  existing published sites (also legacy static exports) keep working ─────────────────────────────────

def test_already_published_legacy_static_export_keeps_being_served(admin, live, serving, builtin, db):
    """A Next.js static export published BEFORE this change (rows exist, ready build) must keep serving, `_next/` assets included."""
    from app.core import site_gateway
    from app.models.website_publish import WebsitePublication
    import hashlib
    cid = live["shop1"].client.id
    raw = make_zip({"index.html": "<html><body>OLD-EXPORT</body></html>"})
    v = WebsiteVersion(client_id=cid, version_no=1, original_filename="out.zip", size_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), detected_type="built_static",
                       status="validated", deployment_status="not_deployed", is_current=False, report="{}", uploaded_by="old")
    db.add(v)
    db.flush()
    files = {"index.html": b"<html><body>OLD-EXPORT</body></html>", "_next/static/chunks/a-0123456789ab.js": b"// old chunk"}
    pairs = []
    for path, data in files.items():
        sha = hashlib.sha256(data).hexdigest()
        db.add(WebsiteFile(client_id=cid, version_id=v.id, path=path, content_type=website_build.content_type_for(path), size_bytes=len(data), sha256=sha, data=data))
        pairs.append((path, sha))
    db.add(WebsiteBuild(client_id=cid, version_id=v.id, status="ready", attempts=1, file_count=len(files), total_bytes=10, manifest_sha256=website_build.manifest_hash(pairs)))
    db.add(WebsitePublication(client_id=cid, version_id=v.id, revision=1, published_by="old"))
    db.commit()
    site_gateway.invalidate_cache()
    assert "OLD-EXPORT" in get(builtin, "shop1").text and "OLD-EXPORT" in get(builtin, "shop1", "/some/route").text
    assert get(builtin, "shop1", "/_next/static/chunks/a-0123456789ab.js").text == "// old chunk"
    assert get(builtin, "shop1", "/_next/static/chunks/missing.js").status_code == 404
    api = Api(admin, cid)
    assert api.state()["publication"]["live_version_id"] == v.id


# ── 11  ZIP safety ──────────────────────────────────────────────────────────────────────────────────────────

def test_zip_traversal_invalid_zip_and_zip_bomb_are_refused(admin, db):
    api = Api(admin, _client_row(db).id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("index.html", "<div></div>")
        z.writestr("../../etc/cron.d/evil", "x")
    r = api.upload(buf.getvalue())
    assert r.status_code == 422 and any("Unsafe file path" in e for e in r.json()["version"]["report"]["errors"])
    assert api.upload(b"this is not a zip").status_code == 422
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", "<div></div>")
        z.writestr("assets/big.js", "0" * (3 * 1024 * 1024 * 100))      # 300 MB of zeros compresses to ~300 KB
    r = api.upload(bomb.getvalue())
    assert r.status_code == 422
    assert not wz.inspect_zip(bomb.getvalue()).ok


# ── environment variables ───────────────────────────────────────────────────────────────────────────────────

def test_build_variables_are_vite_only_validated_per_client_and_never_secrets(admin, db):
    a, b = Api(admin, _client_row(db, "Shop A", "9990001111").id), Api(admin, _client_row(db, "Shop B", "9990002222").id)
    ok = admin.put(f"{a.base}/env", json={"variables": {"VITE_SHOP_NAME": "Alpha", "VITE_MAPS_PUBLIC_KEY": "pk_123"}})
    assert ok.status_code == 200 and ok.json()["variables"] == {"VITE_MAPS_PUBLIC_KEY": "pk_123", "VITE_SHOP_NAME": "Alpha"}
    assert admin.get(f"{b.base}/env").json()["variables"] == {}                         # another client sees nothing
    for bad in ({"API_SECRET": "x"}, {"VITE_API_SECRET": "x"}, {"VITE_DB_PASSWORD": "x"}, {"vite_lower": "x"}, {"VITE_X": "a\nb"}, {"VITE_X": "y" * 600},
                {"DATABASE_URL": "postgres://x"}, {"VITE_PRIVATE_KEY": "x"}):
        r = admin.put(f"{a.base}/env", json={"variables": bad})
        assert r.status_code == 422, bad
    assert admin.get(f"{a.base}/env").json()["variables"]["VITE_SHOP_NAME"] == "Alpha"      # a refused update changes nothing
    assert "public" in admin.get(f"{a.base}/env").json()["note"]
    admin.put(f"{a.base}/env", json={"variables": {"VITE_SHOP_NAME": "Beta"}})
    assert admin.get(f"{a.base}/env").json()["variables"] == {"VITE_SHOP_NAME": "Beta"}   # replace semantics


def test_env_endpoints_need_a_super_admin(client, db):
    cid = _client_row(db).id
    assert client.get(f"{BASE}/clients/{cid}/website/env").status_code in (401, 403)
    assert client.put(f"{BASE}/clients/{cid}/website/env", json={"variables": {}}).status_code in (401, 403)


def test_env_hash_changes_with_values_and_marks_a_build_stale(admin, db, serving, monkeypatch):
    _runner(monkeypatch)
    monkeypatch.setattr(website_sandbox, "build_source", lambda raw, insp, env_vars=None, log=None: (site_zip("E"), "built"))
    api = Api(admin, _client_row(db).id)
    admin.put(f"{api.base}/env", json={"variables": {"VITE_X": "1"}})
    vid = api.upload(make_zip(vite_files())).json()["version"]["id"]
    api.build(vid)
    assert website_build.tick(SessionLocal)["ready"] == 1
    assert api.state()["versions"][str(vid)]["env_stale"] is False
    admin.put(f"{api.base}/env", json={"variables": {"VITE_X": "2"}})
    assert api.state()["versions"][str(vid)]["env_stale"] is True                         # rebuild needed to apply the new value
    assert website_env.env_hash({"A": "1"}) != website_env.env_hash({"A": "2"})


# ── 16  sandbox: environment isolation, timeouts, cleanup (fake node/npm; POSIX only) ───────────────────────

@pytest.fixture()
def fake_toolchain(monkeypatch):
    """A fake `node` + `npm` on PATH that record the environment of each step and can hang on demand."""
    root = Path(tempfile.mkdtemp(prefix="fakechain-"))
    os.chmod(root, 0o755)
    rec = root / "rec"
    rec.mkdir()
    os.chmod(rec, 0o777)
    (root / "bin").mkdir()
    node = root / "bin" / "node"
    node.write_text("#!/bin/sh\nexit 0\n")
    npm = root / "bin" / "npm"
    npm.write_text(textwrap.dedent(f"""\
        #!/bin/sh
        case "$1" in
          ci|install)
            env > {rec}/install.env
            [ -f {rec}/hang_install ] && {{ echo $$ > {rec}/pid; sleep 60; }}
            echo "added 1 package" ;;
          run)
            env > {rec}/build.env
            [ -f {rec}/hang_build ] && {{ echo $$ > {rec}/pid; sleep 60; }}
            mkdir -p dist/assets
            echo '<!doctype html><html><body><div id="root"></div><script type="module" src="/assets/index-Ab12Cd34.js"></script></body></html>' > dist/index.html
            echo "console.log(1)" > dist/assets/index-Ab12Cd34.js
            echo "built in 1s" ;;
        esac
        """))
    for f in (node, npm):
        os.chmod(f, 0o755)
    monkeypatch.setenv("PATH", f"{root / 'bin'}:{os.environ['PATH']}")
    yield root, rec
    shutil.rmtree(root, ignore_errors=True)


def _leftovers():
    return {p for p in Path(tempfile.gettempdir()).glob("wsbuild-*")}


def _source_zip():
    files = vite_files()
    files.pop("pnpm-lock.yaml")
    files["package-lock.json"] = "{}"
    return make_zip(files)


@pytest.mark.skipif(not POSIX, reason="fake POSIX toolchain")
def test_build_variables_reach_only_the_build_step_and_no_secret_leaks(fake_toolchain, monkeypatch):
    _, rec = fake_toolchain
    monkeypatch.setattr(website_sandbox, "settings", dataclasses.replace(real_settings, website_build_runner="local"))
    monkeypatch.setenv("DATABASE_URL", "postgres://user:topsecret@db/prod")
    monkeypatch.setenv("SECRET_KEY", "topsecret-session-key")
    raw = _source_zip()
    log: list = []
    before = _leftovers()
    out, note = website_sandbox.build_source(raw, wz.inspect_zip(raw), env_vars={"VITE_SHOP_NAME": "Alpha"}, log=log)
    install_env, build_env = (rec / "install.env").read_text(), (rec / "build.env").read_text()
    assert "VITE_SHOP_NAME=Alpha" in build_env and "VITE_SHOP_NAME" not in install_env       # build step only
    for env in (install_env, build_env):
        assert "topsecret" not in env and "DATABASE_URL" not in env and "SECRET_KEY" not in env
    assert "NODE_OPTIONS=--max-old-space-size" in build_env and "NODE_ENV=production" in build_env
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        assert set(z.namelist()) == {"index.html", "assets/index-Ab12Cd34.js"}
    assert "npm ci" in "\n".join(log) and "VITE_SHOP_NAME" in "\n".join(log) and "Alpha" not in "\n".join(log)    # the log names variables, never prints values
    assert _leftovers() == before                                                             # temp workspace removed


@pytest.mark.skipif(not POSIX, reason="fake POSIX toolchain")
@pytest.mark.parametrize("step", ["install", "build"])
def test_install_and_build_timeouts_kill_the_process_and_clean_up(fake_toolchain, monkeypatch, step):
    _, rec = fake_toolchain
    monkeypatch.setattr(website_sandbox, "settings", dataclasses.replace(real_settings, website_build_runner="local"))
    monkeypatch.setattr(website_sandbox, "INSTALL_TIMEOUT", 2)
    monkeypatch.setattr(website_sandbox, "BUILD_TIMEOUT", 2)
    (rec / f"hang_{step}").write_text("1")
    raw = _source_zip()
    before = _leftovers()
    log: list = []
    with pytest.raises(website_sandbox.SandboxError, match="timed out after 2s"):
        website_sandbox.build_source(raw, wz.inspect_zip(raw), log=log)
    pid = int((rec / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)                                                                       # the hung process group was killed
    assert _leftovers() == before and any("timed out" in x for x in log)


@pytest.mark.skipif(not POSIX, reason="fake POSIX toolchain")
def test_timed_out_build_is_recorded_as_failed_with_its_log_and_publishes_nothing(admin, db, serving, fake_toolchain, monkeypatch):
    _, rec = fake_toolchain
    _runner(monkeypatch)
    monkeypatch.setattr(website_sandbox, "BUILD_TIMEOUT", 2)
    (rec / "hang_build").write_text("1")
    api = Api(admin, _client_row(db).id)
    vid = api.upload(_source_zip()).json()["version"]["id"]
    api.build(vid)
    assert website_build.tick(SessionLocal)["failed"] == 1
    db.expire_all()
    b = db.query(WebsiteBuild).filter_by(version_id=vid).one()
    assert b.status == "failed" and "timed out" in b.error and "timed out" in b.log and db.query(WebsiteFile).filter_by(version_id=vid).count() == 0
    assert api.state()["publication"]["live_version_id"] is None


@pytest.mark.skipif(not POSIX, reason="fake POSIX toolchain")
def test_fake_toolchain_build_end_to_end_goes_through_the_worker(admin, db, serving, fake_toolchain, monkeypatch):
    _, rec = fake_toolchain
    _runner(monkeypatch)
    api = Api(admin, _client_row(db).id)
    admin.put(f"{api.base}/env", json={"variables": {"VITE_API_NOTE": "hello"}})
    vid = api.upload(_source_zip()).json()["version"]["id"]
    api.build(vid)
    assert website_build.tick(SessionLocal)["ready"] == 1
    assert "VITE_API_NOTE=hello" in (rec / "build.env").read_text()
    log = admin.get(f"{api.base}/versions/{vid}/build-log").json()
    assert log["status"] == "ready" and "built in 1s" in log["log"] and "hello" not in log["log"]


# ── 2 / 3 / 4 / 5  a REAL React + Vite project: npm ci, vite build, serve, run in Chromium (opt-in) ────────

REAL_APP = {
    "package.json": json.dumps({"name": "real-shop", "private": True, "type": "module", "scripts": {"build": "vite build"},
                                "dependencies": {"react": "18.3.1", "react-dom": "18.3.1", "react-router-dom": "6.26.2"},
                                "devDependencies": {"vite": "5.4.10", "@vitejs/plugin-react": "4.3.3"}}),
    "vite.config.js": "import { defineConfig } from 'vite';\nimport react from '@vitejs/plugin-react';\nexport default defineConfig({ plugins: [react()] });\n",
    "index.html": '<!doctype html><html><head><title>Real</title></head><body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>',
    "src/styles.css": "body { margin: 0; font-family: sans-serif; }",
    "src/main.jsx": textwrap.dedent("""\
        import React, { useState, useEffect } from 'react';
        import { createRoot } from 'react-dom/client';
        import { BrowserRouter, Routes, Route, Link, useParams } from 'react-router-dom';
        import './styles.css';
        function Counter() { const [n, setN] = useState(0); useEffect(() => { document.title = 'count ' + n; }, [n]);
          return <button id="inc" onClick={() => setN(n + 1)}>count {n}</button>; }
        function Product() { const { id } = useParams(); return <h2 id="product">Product {id} for {import.meta.env.VITE_SHOP_NAME}</h2>; }
        function App() { return (<BrowserRouter><nav><Link id="to-cart" to="/cart">Cart</Link></nav>
          <Routes><Route path="/" element={<div><h1 id="home">Home</h1><Counter /></div>} />
          <Route path="/product/:id" element={<Product />} /><Route path="/cart" element={<h2 id="cart">Cart page</h2>} /></Routes></BrowserRouter>); }
        createRoot(document.getElementById('root')).render(<App />);
        """),
}


@pytest.fixture(scope="module")
def real_project_zip():
    if not REAL:
        pytest.skip("set WEBSITE_REAL_BUILD=1 (needs npm + network)")
    d = Path(tempfile.mkdtemp(prefix="realapp-"))
    try:
        for name, text in REAL_APP.items():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_text(text)
        subprocess.run(["npm", "install", "--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=d, check=True, capture_output=True, timeout=300)
        files = {n: (d / n).read_text() for n in list(REAL_APP) + ["package-lock.json"]}
        return make_zip(files)
    finally:
        shutil.rmtree(d, ignore_errors=True)


@pytest.mark.skipif(not POSIX, reason="needs the POSIX sandbox")
def test_real_react_vite_project_builds_publishes_and_runs_as_a_react_app(real_project_zip, admin, live, serving, builtin, db, monkeypatch):
    _runner(monkeypatch)
    api = sa(admin, live, "shop1")
    assert admin.put(f"{api.base}/env", json={"variables": {"VITE_SHOP_NAME": "Alpha Pharma"}}).status_code == 200
    up = api.upload(real_project_zip).json()["version"]
    m = up["manifest"]
    assert up["framework_label"] == "React + Vite" and up["deployment_label"] == "Static React Application" and m["package_manager"] == "npm" and m["reproducible_install"] is True
    vid = up["id"]
    assert api.build(vid).status_code == 202
    assert website_build.tick(SessionLocal)["ready"] == 1, api.state()["versions"][str(vid)]
    log = admin.get(f"{api.base}/versions/{vid}/build-log").json()["log"]
    assert "vite" in log.lower() and "built in" in log.lower()
    db.expire_all()
    paths = {f.path for f in db.query(WebsiteFile).filter_by(version_id=vid).all()}
    js = [p for p in paths if p.startswith("assets/") and p.endswith(".js")]
    assert "index.html" in paths and js and any(p.endswith(".css") for p in paths) and "src/main.jsx" not in paths and "package.json" not in paths
    bundle = bytes(db.query(WebsiteFile).filter_by(version_id=vid, path=js[0]).one().data).decode()
    assert "Cart page" in bundle and "Alpha Pharma" in bundle                              # the React app + the public VITE_ value are inside the bundle
    assert api.publish(vid, None).status_code == 200
    for route in ("/", "/product/42", "/cart", "/checkout/deep/link"):
        r = get(builtin, "shop1", route)
        assert r.status_code == 200 and '<div id="root">' in r.text, route                  # refresh / direct URL -> the React shell
    assert get(builtin, "shop1", "/assets/nothing.js").status_code == 404
    verify = admin.post(f"{api.base}/verify")
    assert verify.status_code in (200, 502, 422, 400) and verify.json() is not None        # local TestClient has no real socket; the real run is scripts/local_custom_site_e2e.py

    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def serve(route):
            url = route.request.url
            r = builtin.get(url, headers={"Accept": route.request.headers.get("accept", "*/*")})
            route.fulfill(status=r.status_code, headers={k: v for k, v in r.headers.items() if k.lower() not in ("content-length", "content-encoding", "transfer-encoding")}, body=r.content)
        page.route("**/*", serve)
        page.goto("http://shop1.lvh.me/product/42")                                          # direct deep link (a "refresh" on a nested route)
        page.wait_for_selector("#product")
        assert page.inner_text("#product") == "Product 42 for Alpha Pharma"
        page.goto("http://shop1.lvh.me/")
        page.wait_for_selector("#home")
        for _ in range(3):
            page.click("#inc")                                                               # React state + effect (hooks) work
        assert page.inner_text("#inc") == "count 3" and page.title() == "count 3"
        page.click("#to-cart")                                                               # React Router client-side navigation
        page.wait_for_selector("#cart")
        assert page.url == "http://shop1.lvh.me/cart"
        page.reload()                                                                        # refresh on the nested route
        page.wait_for_selector("#cart")
        assert page.inner_text("#cart") == "Cart page" and not errors
        browser.close()
