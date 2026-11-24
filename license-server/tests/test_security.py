"""Rate limits, headers, proxy handling, public key endpoint, isolation from backend/, no private key in the tree."""
import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from license_server.main import create_app
from license_server.verify import verify_keyset

from .conftest import activate, code, make_settings, nonce, refresh

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent


def limited_client(tmp_path, signer, clock, engine, **env):
    app = create_app(make_settings(tmp_path, signer, **env), signer=signer, clock=clock, engine=engine)
    return app, TestClient(app)


def test_activate_rate_limit_per_ip_and_window_reset(tmp_path, signer, clock, engine):
    app, c = limited_client(tmp_path, signer, clock, engine, LICENSE_RL_ACTIVATE_IP_PER_MIN=3)
    with c:
        for _ in range(3):
            assert code(activate(c, "MVLK-AAAAA-AAAAA-AAAAA-AAAAA")) == "licence_unknown"
        r = activate(c, "MVLK-AAAAA-AAAAA-AAAAA-AAAAA")
        assert r.status_code == 429 and code(r) == "rate_limited" and int(r.headers["Retry-After"]) > 0
        clock.advance(seconds=61)
        assert code(activate(c, "MVLK-AAAAA-AAAAA-AAAAA-AAAAA")) == "licence_unknown"


def test_activate_rate_limit_per_licence_key_defeats_guessing_from_many_ips(tmp_path, signer, clock, engine):
    app, c = limited_client(tmp_path, signer, clock, engine, LICENSE_RL_ACTIVATE_KEY_PER_10MIN=2)
    with c:
        key = "MVLK-AAAAA-AAAAA-AAAAA-AAAAA"
        assert activate(c, key).status_code == 404 and activate(c, key).status_code == 404
        assert activate(c, key).status_code == 429
        assert activate(c, "MVLK-BBBBB-BBBBB-BBBBB-BBBBB").status_code == 404      # another key has its own bucket


def test_refresh_rate_limit_per_device(tmp_path, signer, clock, engine):
    app, c = limited_client(tmp_path, signer, clock, engine, LICENSE_RL_REFRESH_DEVICE_PER_MIN=2)
    with c:
        body = {"device_id": "33333333-3333-3333-3333-333333333333", "device_secret": "s" * 30, "fingerprint_hash": "a" * 64}
        codes = [c.post("/v1/licences/refresh", json=body | {"nonce": nonce()}).status_code for _ in range(3)]
        assert codes == [404, 404, 429]


def test_admin_login_ip_limit_and_api_limit(tmp_path, signer, clock, engine):
    app, c = limited_client(tmp_path, signer, clock, engine, LICENSE_RL_ADMIN_LOGIN_IP_PER_MIN=2, LICENSE_RL_ADMIN_API_PER_MIN=3)
    with c:
        bad = {"username": "x", "password": "y"}
        assert [c.post("/admin/v1/auth/login", json=bad).status_code for _ in range(3)] == [401, 401, 429]
    from .conftest import Admin
    app2, c2 = limited_client(tmp_path, signer, clock, engine, LICENSE_RL_ADMIN_API_PER_MIN=3)
    with c2:
        a = Admin(c2, app2)
        assert [a.get("/admin/v1/summary").status_code for _ in range(4)] == [200, 200, 200, 429]
        clock.advance(seconds=61)
        assert a.get("/admin/v1/summary").status_code == 200


def test_forwarded_header_is_ignored_unless_proxy_is_trusted(tmp_path, signer, clock, engine):
    app, c = limited_client(tmp_path, signer, clock, engine, LICENSE_RL_ACTIVATE_IP_PER_MIN=2)
    with c:
        statuses = [activate_with_xff(c, f"9.9.9.{i}") for i in range(3)]
        assert statuses == [404, 404, 429]                       # spoofed X-Forwarded-For does not give a fresh bucket
    app, c = limited_client(tmp_path, signer, clock, engine, LICENSE_RL_ACTIVATE_IP_PER_MIN=2, LICENSE_TRUST_PROXY_HOPS=1)
    with c:
        assert [activate_with_xff(c, "1.1.1.1") for _ in range(3)] == [404, 404, 429]
        assert activate_with_xff(c, "2.2.2.2") == 404            # behind the ALB each real client address has its own bucket


def activate_with_xff(c, ip):
    body = {"license_key": "MVLK-AAAAA-AAAAA-AAAAA-AAAAA", "fingerprint_hash": "a" * 64, "device_name": "x", "nonce": nonce()}
    return c.post("/v1/licences/activate", json=body, headers={"X-Forwarded-For": ip}).status_code


def test_responses_are_not_cacheable_and_docs_are_off(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_unexpected_error_hides_details(app, client, monkeypatch):
    from license_server.services import licences
    monkeypatch.setattr(licences, "activate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db password is hunter2")))
    with TestClient(app, raise_server_exceptions=False) as c:
        r = activate(c, "MVLK-AAAAA-AAAAA-AAAAA-AAAAA")
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error" and "hunter2" not in r.text


def test_public_keys_endpoint_and_signed_statement(client, accepted, signer):
    r = client.get("/v1/keys").json()
    assert r["purpose"] == "licence" and r["token_alg"] == "EdDSA" and [k["kid"] for k in r["keys"]] == ["lic-test-1"]
    doc = verify_keyset(r["statement"], accepted)
    assert doc["keys"] == r["keys"]
    assert "private" not in str(r).lower()


def test_each_activation_gets_a_distinct_response_id(client, admin):
    import json
    from license_server.verify import b64u_decode
    lic = admin.new_licence()
    a = activate(client, lic["key"]).json()
    ids = {json.loads(b64u_decode(refresh(client, a).json()["token"].split(".")[1]))["response_id"] for _ in range(3)}
    assert len(ids) == 3


# ---------------------------------------------------------------- isolation (acceptance)
def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                yield a.name
        elif isinstance(n, ast.ImportFrom):
            yield ("." * n.level) + (n.module or "")


def test_license_server_imports_nothing_from_backend():
    """Static: no import statement anywhere in license-server/ names the desktop backend package (`app`) or a path into it."""
    offenders = []
    for path in ROOT.rglob("*.py"):
        if ".venv" in path.parts or "__pycache__" in path.parts:
            continue
        for mod in _imports(path):
            top = mod.lstrip(".").split(".")[0]
            if top in {"app", "backend", "scripts"} or "backend" in mod:
                offenders.append(f"{path.relative_to(ROOT)}: {mod}")
    assert not offenders, offenders


def test_license_server_never_references_the_backend_folder():
    pattern = re.compile(r"(\.\./backend|backend[\\/]app|from app\.|import app\b)")
    hits = []
    for path in ROOT.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".ini", ".txt", ".toml", ".cfg", ".mako"} and "__pycache__" not in path.parts and path.name != "test_security.py":
            for i, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if pattern.search(line):
                    hits.append(f"{path.relative_to(ROOT)}:{i}")
    assert not hits, hits


def test_runtime_import_of_the_whole_server_loads_no_backend_module():
    code_ = ("import sys; sys.path.insert(0, %r); import license_server.main, license_server.cli, license_server.migrate, license_server.verify; "
             "bad=[m for m in sys.modules if m=='app' or m.startswith('app.')]; print('LOADED', bad)") % str(ROOT)
    out = subprocess.run([sys.executable, "-c", code_], capture_output=True, text=True, cwd=ROOT).stdout
    assert "LOADED []" in out, out


PRIVATE_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(private_?key|signing_?key|secret)[\w]*\s*[:=]\s*['\"]?[A-Za-z0-9+/_-]{43}=?['\"]?\s*$"),
]


def test_no_private_key_material_anywhere_in_the_tree():
    bad = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix in {".private", ".pem", ".key", ".seed", ".p12", ".pfx"} or path.name in {".env", "id_rsa"}:
            bad.append(f"forbidden file name: {path.relative_to(ROOT)}")
            continue
        if path.suffix in {".pyc"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pat in PRIVATE_PATTERNS:
            for line in text.splitlines():
                if pat.search(line) and path.name != "test_security.py":
                    bad.append(f"{path.relative_to(ROOT)}: {line[:60]}")
    assert not bad, bad


def test_public_key_file_has_only_public_data():
    import json
    doc = json.loads((ROOT / "keys" / "license_public_keys.json").read_text())
    assert doc["purpose"] == "licence" and doc["environment"] == "dev"
    for k in doc["keys"]:
        assert set(k) <= {"kid", "alg", "public_key_b64", "status", "not_before", "not_after", "note"}
        import base64
        assert len(base64.b64decode(k["public_key_b64"])) == 32
