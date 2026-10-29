"""
Custom Website Manager - ZIP inspection + Super Admin version API (routers/website_manager.py, core/website_zip.py).
Written WITHOUT being run in the assistant sandbox.
"""
import io
import json
import zipfile
from datetime import date, timedelta

from app.core import website_zip as wz
from app.core.auth import hash_password
from app.models.platform import Client, PlatformAuditLog, SubscriptionPlan, SuperAdmin
from app.models.website import WebsitePackage, WebsiteVersion

BASE = "/api/superadmin"
PW = "root-pass-123"
INDEX = '<!doctype html><html><body><div id="root"></div><script type="module" src="/assets/index-abc12345.js"></script></body></html>'
APP_JS = 'fetch("/api/storefront/public/products").then(r => r.json());'


def make_zip(files: dict, extra=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
        if extra:
            extra(z)
    return buf.getvalue()


GOOD = {"index.html": INDEX, "assets/index-abc12345.js": APP_JS, "assets/site.css": "body{margin:0}"}


# ── inspector (pure) ─────────────────────────────────────────────────────────

def test_built_static_output_is_accepted_and_detected():
    r = wz.inspect_zip(make_zip(GOOD))
    assert r.ok and r.detected_type == "built_static" and r.uses_public_api and r.entry == "index.html"


def test_plain_static_site_and_single_top_folder():
    r = wz.inspect_zip(make_zip({"site/index.html": "<html><body>hi</body></html>", "site/style.css": "a{}"}))
    assert r.ok and r.detected_type == "static_site" and r.root_prefix == "site/"
    assert any("public" in w.lower() for w in r.warnings)   # no use of the public API -> advisory warning


def test_vite_react_source_is_detected():
    pkg = json.dumps({"name": "shop", "scripts": {"build": "vite build"}, "dependencies": {"react": "^18"}, "devDependencies": {"vite": "^5"}})
    r = wz.inspect_zip(make_zip({"package.json": pkg, "index.html": "<div id=root></div>", "src/main.tsx": APP_JS}))
    assert r.ok and r.detected_type == "react_vite_source" and r.package["has_vite"]


def test_package_json_without_vite_or_build_script_is_refused():
    r = wz.inspect_zip(make_zip({"package.json": json.dumps({"dependencies": {"express": "4"}}), "index.html": "x", "src/a.js": "1"}))
    assert not r.ok
    r = wz.inspect_zip(make_zip({"package.json": json.dumps({"devDependencies": {"vite": "5"}}), "index.html": "x", "src/a.js": "1"}))
    assert not r.ok and any("build" in e for e in r.errors)


def test_install_lifecycle_script_is_only_a_warning():
    pkg = json.dumps({"scripts": {"build": "vite build", "postinstall": "node x.js"}, "devDependencies": {"vite": "5"}})
    r = wz.inspect_zip(make_zip({"package.json": pkg, "index.html": "x", "src/a.js": "1"}))
    assert r.ok and any("postinstall" in w for w in r.warnings)


def test_missing_index_not_a_zip_empty_and_corrupt():
    assert not wz.inspect_zip(make_zip({"about.html": "x"})).ok
    assert not wz.inspect_zip(b"this is not a zip at all, really").ok
    assert not wz.inspect_zip(make_zip({})).ok
    assert not wz.inspect_zip(make_zip(GOOD)[:-30]).ok


def test_path_traversal_absolute_and_backslash_paths_are_refused():
    for bad in ("../evil.js", "a/../../evil.js", "/etc/passwd", "C:/x.js"):
        z = make_zip({"index.html": INDEX}, extra=lambda zf, n=bad: zf.writestr(n, "x"))
        r = wz.inspect_zip(z)
        assert not r.ok, bad
    # A backslash name cannot be written into a ZIP on Windows (zipfile turns "\\" into "/"), so the rule is checked directly.
    for bad in ("a\\b.js", "..\\x.js", "a/b\\c.js"):
        assert wz._bad_path(bad), bad
    assert wz._bad_path("a/b.js") is None


def test_symlink_member_is_refused():
    def add(zf):
        info = zipfile.ZipInfo("assets/link.js")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "/etc/passwd")
    assert not wz.inspect_zip(make_zip(GOOD, extra=add)).ok


def test_dangerous_types_secrets_nested_archives_and_unknown_types_are_refused():
    for name in ("run.php", "tool.exe", "x.sh", "id.pem", ".env", "nested.zip", "data.bin", "notes.docx", ".git/config", "node_modules/a/index.js"):
        r = wz.inspect_zip(make_zip({"index.html": INDEX, name: "x"}))
        assert not r.ok, name
    assert wz.inspect_zip(make_zip({"index.html": INDEX, ".env.example": "VITE_X="})).ok


def test_encrypted_member_is_refused():
    raw = bytearray(make_zip(GOOD))
    # set the "encrypted" general-purpose flag (bit 0) on every central-directory header
    i = 0
    while True:
        i = raw.find(b"PK\x01\x02", i)
        if i < 0:
            break
        raw[i + 8] |= 1
        i += 4
    assert not wz.inspect_zip(bytes(raw)).ok


def test_lying_size_header_is_refused():
    raw = bytearray(make_zip({"index.html": INDEX, "assets/a.js": "x" * 5000}))
    i = raw.find(b"PK\x01\x02")
    raw[i + 24:i + 28] = (10).to_bytes(4, "little")   # declare 10 bytes for the first member
    assert not wz.inspect_zip(bytes(raw)).ok


def test_limits(monkeypatch):
    monkeypatch.setattr(wz, "MAX_FILES", 3)
    assert not wz.inspect_zip(make_zip({"index.html": INDEX, "a.js": "1", "b.js": "2", "c.js": "3"})).ok
    monkeypatch.setattr(wz, "MAX_FILES", 3000)
    monkeypatch.setattr(wz, "MAX_ZIP_BYTES", 100)
    assert not wz.inspect_zip(make_zip(GOOD)).ok
    monkeypatch.setattr(wz, "MAX_ZIP_BYTES", 25 * 1024 * 1024)
    monkeypatch.setattr(wz, "MAX_TOTAL_UNCOMPRESSED", 1000)
    assert not wz.inspect_zip(make_zip({"index.html": INDEX, "a.js": "y" * 2000})).ok


def test_advisory_warnings_for_hardcoded_data_tenant_ids_and_foreign_hosts():
    files = {"index.html": INDEX, "assets/index-abc12345.js": 'const client_id = 5; fetch("https://evil.example.com/x")',
             "data/products.json": '[{"name":"A","price":10}]'}
    r = wz.inspect_zip(make_zip(files))
    assert r.ok
    text = " ".join(r.warnings)
    assert "client_id" in text and "evil.example.com" in text and "hard-coded" in text


# ── API ──────────────────────────────────────────────────────────────────────

def _admin_login(client, db):
    db.add(SuperAdmin(username="root", password_hash=hash_password(PW), is_active=True, email="root@example.com"))
    db.commit()
    assert client.post(f"{BASE}/login", json={"username": "root", "password": PW}).status_code == 200


def _client_row(db, shop="Shop One", mobile="9990001111"):
    plan = db.query(SubscriptionPlan).first() or SubscriptionPlan(name="Pro", price_monthly=500, max_users=5, max_products=100, max_bills_per_month=100)
    db.add(plan)
    db.flush()
    c = Client(shop_name=shop, owner_name="Own Er", mobile=mobile, plan_id=plan.id, subscription_expiry=date.today() + timedelta(days=30))
    db.add(c)
    db.commit()
    return c


def _up(client, cid, raw, name="site.zip", label=""):
    return client.post(f"{BASE}/clients/{cid}/website/versions", params={"filename": name, "label": label},
                       content=raw, headers={"Content-Type": "application/zip"})


def test_requires_super_admin_before_anything_else(client, db):
    c = _client_row(db)
    assert client.get(f"{BASE}/clients/{c.id}/website").status_code == 403
    assert _up(client, c.id, make_zip(GOOD)).status_code == 403
    assert client.get(f"{BASE}/clients/999/website").status_code == 403


def test_client_owner_cannot_use_the_manager(client, db, make_tenant):
    c, _ = make_tenant()
    r = client.post("/api/auth/login", json={"username": "ownerA", "password": "correct-horse-battery"})
    assert r.status_code == 200
    assert client.get(f"{BASE}/clients/{c.id}/website").status_code == 403
    assert _up(client, c.id, make_zip(GOOD)).status_code == 403


def test_upload_creates_validated_version_nothing_deployed(client, db):
    _admin_login(client, db)
    c = _client_row(db)
    r = _up(client, c.id, make_zip(GOOD), label="Diwali look")
    assert r.status_code == 200, r.text
    v = r.json()["version"]
    assert v["version_no"] == 1 and v["status"] == "validated" and v["detected_type"] == "built_static"
    assert v["deployment_status"] == "not_deployed" and v["is_current"] is False and v["label"] == "Diwali look"
    ov = client.get(f"{BASE}/clients/{c.id}/website").json()
    assert ov["deployment"]["available"] is False and ov["current_version_id"] is None and len(ov["versions"]) == 1
    assert db.query(WebsitePackage).filter_by(client_id=c.id).count() == 1
    assert db.query(PlatformAuditLog).filter_by(action="website.version_upload", target_client_id=c.id).count() == 1


def test_failed_upload_keeps_the_current_version(client, db):
    _admin_login(client, db)
    c = _client_row(db)
    v1 = _up(client, c.id, make_zip(GOOD)).json()["version"]
    assert client.post(f"{BASE}/clients/{c.id}/website/versions/{v1['id']}/select").status_code == 200
    bad = _up(client, c.id, make_zip({"index.html": INDEX, "shell.php": "<?php"}))
    assert bad.status_code == 422
    body = bad.json()
    assert body["success"] is False and body["current_version_unchanged"] is True and body["version"]["status"] == "rejected"
    ov = client.get(f"{BASE}/clients/{c.id}/website").json()
    assert ov["current_version_id"] == v1["id"]
    rejected = db.query(WebsiteVersion).filter_by(client_id=c.id, status="rejected").one()
    assert db.query(WebsitePackage).filter_by(version_id=rejected.id).count() == 0   # no bytes kept for a refused ZIP
    assert db.query(PlatformAuditLog).filter_by(action="website.version_rejected").count() == 1


def test_not_a_zip_and_wrong_extension_and_empty_body(client, db):
    _admin_login(client, db)
    c = _client_row(db)
    assert _up(client, c.id, b"hello world, not a zip").status_code == 422
    assert _up(client, c.id, make_zip(GOOD), name="site.exe").status_code == 400
    assert _up(client, c.id, b"").status_code == 400


def test_oversize_upload_is_refused_without_a_version(client, db, monkeypatch):
    _admin_login(client, db)
    c = _client_row(db)
    monkeypatch.setattr(wz, "MAX_ZIP_BYTES", 200)
    r = _up(client, c.id, make_zip(GOOD))
    assert r.status_code == 413
    assert db.query(WebsiteVersion).filter_by(client_id=c.id).count() == 0


def test_versions_are_numbered_per_client_and_isolated(client, db):
    _admin_login(client, db)
    a = _client_row(db, "A", "9990001111")
    b = _client_row(db, "B", "9990002222")
    va1 = _up(client, a.id, make_zip(GOOD)).json()["version"]
    va2 = _up(client, a.id, make_zip(GOOD)).json()["version"]
    vb1 = _up(client, b.id, make_zip(GOOD)).json()["version"]
    assert (va1["version_no"], va2["version_no"], vb1["version_no"]) == (1, 2, 1)
    # a version id of client A is a plain 404 under client B, for every action
    for method, suffix in (("get", ""), ("get", "/download"), ("post", "/select"), ("delete", "")):
        r = getattr(client, method)(f"{BASE}/clients/{b.id}/website/versions/{va1['id']}{suffix}")
        assert r.status_code == 404, (method, suffix)
    assert [v["id"] for v in client.get(f"{BASE}/clients/{b.id}/website").json()["versions"]] == [vb1["id"]]
    assert client.get(f"{BASE}/clients/9999/website").status_code == 404


def test_select_moves_the_single_current_marker_and_never_deploys(client, db):
    _admin_login(client, db)
    c = _client_row(db)
    v1 = _up(client, c.id, make_zip(GOOD)).json()["version"]
    v2 = _up(client, c.id, make_zip(GOOD)).json()["version"]
    r1 = client.post(f"{BASE}/clients/{c.id}/website/versions/{v1['id']}/select")
    assert r1.status_code == 200 and "NOT deployed" in r1.json()["message"]
    client.post(f"{BASE}/clients/{c.id}/website/versions/{v2['id']}/select")
    rows = {v.version_no: v for v in db.query(WebsiteVersion).filter_by(client_id=c.id).all()}
    db.expire_all()
    cur = db.query(WebsiteVersion).filter_by(client_id=c.id, is_current=True).all()
    assert [v.version_no for v in cur] == [2] and all(v.deployment_status == "not_deployed" for v in rows.values())


def test_rejected_version_cannot_be_selected_or_downloaded(client, db):
    _admin_login(client, db)
    c = _client_row(db)
    bad = _up(client, c.id, make_zip({"nope.html": "x"})).json()["version"]
    assert client.post(f"{BASE}/clients/{c.id}/website/versions/{bad['id']}/select").status_code == 409
    assert client.get(f"{BASE}/clients/{c.id}/website/versions/{bad['id']}/download").status_code == 404


def test_download_returns_the_original_zip_and_delete_rules(client, db):
    _admin_login(client, db)
    c = _client_row(db)
    raw = make_zip(GOOD)
    v1 = _up(client, c.id, raw).json()["version"]
    dl = client.get(f"{BASE}/clients/{c.id}/website/versions/{v1['id']}/download")
    assert dl.status_code == 200 and dl.content == raw and dl.headers["content-type"] == "application/zip"
    client.post(f"{BASE}/clients/{c.id}/website/versions/{v1['id']}/select")
    assert client.delete(f"{BASE}/clients/{c.id}/website/versions/{v1['id']}").status_code == 409   # current
    v2 = _up(client, c.id, raw).json()["version"]
    assert client.delete(f"{BASE}/clients/{c.id}/website/versions/{v2['id']}").status_code == 200
    assert db.query(WebsitePackage).filter_by(version_id=v2["id"]).count() == 0
    assert client.get(f"{BASE}/clients/{c.id}/website/versions/{v2['id']}").status_code == 404


def test_stored_version_cap(client, db, monkeypatch):
    from app.routers import website_manager as wm
    monkeypatch.setattr(wm, "MAX_STORED_VERSIONS", 1)
    _admin_login(client, db)
    c = _client_row(db)
    assert _up(client, c.id, make_zip(GOOD)).status_code == 200
    assert _up(client, c.id, make_zip(GOOD)).status_code == 422


def test_overview_reports_existing_storefront_status_read_only(client, db):
    _admin_login(client, db)
    c = _client_row(db)
    ov = client.get(f"{BASE}/clients/{c.id}/website").json()
    assert ov["storefront"] == {"exists": False, "status": None, "slug": None, "active_hostnames": []}
    assert "Website Builder" in ov["deployment"]["note"]


def test_no_business_data_endpoints_exist_on_the_manager():
    from app.routers import website_manager as wm
    paths = {r.path for r in wm.router.routes}
    assert all("/website" in p for p in paths)
    for word in ("product", "price", "stock", "offer", "order", "customer", "payment", "refund", "inventory"):
        assert not any(word in p for p in paths), word
