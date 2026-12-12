"""Desktop licence client (S3b): keys, fingerprint, licence file, transport, import isolation. No licence server needed here."""
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app.licensing import fingerprint as fpm
from app.licensing import keys as keymod
from app.licensing import transport as tr
from app.licensing.store import LicenceStore, StoreProblem, mac_key_from_secret

BACKEND = Path(__file__).resolve().parents[1]
SERVER = BACKEND.parent / "license-server"


# ───────────── copies of S3a files stay identical ─────────────
@pytest.mark.skipif(not SERVER.exists(), reason="license-server/ not next to backend/")
def test_shared_verifier_matches_server_reference():
    import ast

    desktop = (BACKEND / "app/licensing/verify.py").read_text(encoding="utf-8")
    server = (SERVER / "license_server/verify.py").read_text(encoding="utf-8")
    desktop_tree = ast.parse(desktop)
    desktop_tree.body = [
        node for node in desktop_tree.body
        if not (isinstance(node, ast.FunctionDef) and node.name == "verify_owner_recovery")
    ]
    assert ast.dump(desktop_tree) == ast.dump(ast.parse(server))


@pytest.mark.skipif(not SERVER.exists(), reason="license-server/ not next to backend/")
def test_embedded_keys_equal_the_published_key_file():
    from app.licensing.embedded_keys import KEY_FILE
    assert KEY_FILE == json.loads((SERVER / "keys/license_public_keys.json").read_text(encoding="utf-8"))
    ks = keymod.load_embedded()
    assert ks.active_kid == next(key["kid"] for key in KEY_FILE["keys"] if key["status"] == "active")
    assert ks.environment == KEY_FILE["environment"]
    assert all(len(public_key) == 32 for public_key in ks.keys.values())


def test_licensing_code_never_imports_the_licence_server_or_holds_private_material():
    for f in (BACKEND / "app/licensing").glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "import license_server" not in text and "from license_server" not in text, f.name
        assert "-----BEGIN" not in text, f.name                      # no PEM block of any kind
    emb = (BACKEND / "app/licensing/embedded_keys.py").read_text(encoding="utf-8").lower()
    assert "private_key" not in emb and "seed" not in emb.replace("license-server", "")


def test_cloud_process_does_not_load_the_licensing_package_and_desktop_does(tmp_path):
    def run2(mode):
        env = dict(os.environ, APP_ENV="testing", SECRET_KEY="x" * 40, DATABASE_URL="sqlite://", MEDVERSE_HOME=str(tmp_path / "home"), PYTHONPATH=str(BACKEND))
        env.pop("DEPLOY_MODE", None)
        if mode:
            env["DEPLOY_MODE"] = mode
        code = "import sys; import app.main; print(any(m == 'app.licensing' or m.startswith('app.licensing.') for m in sys.modules))"
        out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr[-500:]
        return out.stdout.strip()
    assert run2(None) == "False"
    assert run2("single") == "True"


# ───────────── key files ─────────────
def _doc(**over):
    from app.licensing.embedded_keys import KEY_FILE
    d = json.loads(json.dumps(KEY_FILE))
    d.update(over)
    return d


def test_key_file_rules():
    for bad in (_doc(purpose="update"), _doc(schema=2), _doc(keys=[]), "x"):
        with pytest.raises(keymod.KeyFileError):
            keymod.parse_key_file(bad)
    d = _doc()
    d["keys"][0]["private_key_b64"] = "AAAA"
    with pytest.raises(keymod.KeyFileError, match="private"):
        keymod.parse_key_file(d)
    d = _doc()
    d["keys"].append(dict(d["keys"][0], kid="other", status="active"))
    with pytest.raises(keymod.KeyFileError, match="exactly one active"):
        keymod.parse_key_file(d)
    d = _doc()
    d["keys"].append(dict(d["keys"][0], status="next"))            # duplicate kid
    with pytest.raises(keymod.KeyFileError, match="duplicate"):
        keymod.parse_key_file(d)
    d = _doc()
    d["keys"][0]["public_key_b64"] = "AAAA"
    with pytest.raises(keymod.KeyFileError, match="valid Ed25519"):
        keymod.parse_key_file(d)
    d = _doc()
    d["keys"].append(dict(d["keys"][0], kid="next-fixture-key", status="next"))
    ks = keymod.parse_key_file(d)
    assert set(ks.keys) == {key["kid"] for key in d["keys"]}
    assert ks.active_kid == next(key["kid"] for key in d["keys"] if key["status"] == "active")


def test_key_override_only_for_dev_runs_and_never_for_prod_keys(tmp_path):
    f = tmp_path / "k.json"
    f.write_text(json.dumps(_doc(environment="test")))
    own = {"MEDVERSE_LICENSE_PUBLIC_KEYS_FILE": str(f)}
    assert keymod.resolve_keys(own, debug=False).environment == "dev"                 # ignored in a production run: embedded keys
    assert keymod.resolve_keys(own, debug=True).environment == "test"
    assert keymod.resolve_keys(dict(own, MEDVERSE_ALLOW_DEV_LICENCE_KEYS="1"), debug=False).environment == "test"
    f.write_text(json.dumps(_doc(environment="prod")))
    with pytest.raises(keymod.KeyFileError, match="cannot be overridden"):
        keymod.resolve_keys(own, debug=True)
    with pytest.raises(keymod.KeyFileError):
        keymod.resolve_keys({"MEDVERSE_LICENSE_PUBLIC_KEYS_FILE": str(tmp_path / "missing.json")}, debug=True)


def test_production_build_ignores_override_even_when_debug_is_enabled(monkeypatch):
    monkeypatch.setattr(keymod, "PRODUCTION_LICENSING", True)
    overrides = {"MEDVERSE_LICENSE_PUBLIC_KEYS_FILE": "missing.json", "MEDVERSE_ALLOW_DEV_LICENCE_KEYS": "1"}
    with pytest.raises(keymod.KeyFileError, match="embedded production"):
        keymod.resolve_keys(overrides, debug=True)
    production_keys = keymod.parse_key_file(_doc(environment="prod"))
    monkeypatch.setattr(keymod, "load_embedded", lambda: production_keys)
    assert keymod.resolve_keys(overrides, debug=True) is production_keys


def test_production_staging_rejects_development_keys_relabelled_as_production(tmp_path, monkeypatch):
    from scripts.desktop_build.stage import StageError, _production_registry

    path = tmp_path / "public.json"
    monkeypatch.setenv("MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE", str(path))
    document = _doc(environment="prod")
    for entry in document["keys"]:
        entry.pop("note", None)
        entry["kid"] += "-renamed"
    path.write_text(json.dumps(document))
    with pytest.raises(StageError, match="distinct from the development"):
        _production_registry()


def test_production_staging_accepts_only_the_public_registry_shape(tmp_path, monkeypatch):
    from scripts.desktop_build.stage import StageError, _production_registry

    path = tmp_path / "public.json"
    monkeypatch.setenv("MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE", str(path))
    document = _doc(environment="prod", keys=[{
        "kid": "fixture", "alg": "Ed25519", "status": "active",
        "public_key_b64": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=",
    }])
    path.write_text(json.dumps(document))
    assert _production_registry() == document
    document["private_key_b64"] = "test-only"
    path.write_text(json.dumps(document))
    with pytest.raises(StageError, match="Invalid production licence public-key registry"):
        _production_registry()


# ───────────── fingerprint ─────────────
PARTS = {"machine_id": "4c4c4544-0038-5a10-8051-b8c04f4e3332", "cpu": "Intel(R) Core(TM) i5-10400", "board": "Dell|0X1234|OptiPlex", "arch": "AMD64"}


def test_fingerprint_is_64_hex_stable_and_hides_the_raw_parts():
    a = fpm.compute_fingerprint(PARTS)
    assert fpm.is_fingerprint(a) and a == fpm.compute_fingerprint(dict(PARTS)) == fpm.device_fingerprint(lambda: PARTS)
    for raw in PARTS.values():
        assert raw.lower() not in a
    assert a != hashlib.sha256(PARTS["machine_id"].encode()).hexdigest()           # not derivable from the public id alone
    assert a != hashlib.sha256("|".join(PARTS.values()).encode()).hexdigest()
    assert a != hashlib.sha256(f"v1\x1f{PARTS['machine_id']}\x1f{PARTS['cpu'].lower()}\x1f{PARTS['board'].lower()}\x1f{PARTS['arch'].lower()}".encode()).hexdigest()


@pytest.mark.parametrize("field", list(PARTS))
def test_every_part_changes_the_fingerprint(field):
    assert fpm.compute_fingerprint(dict(PARTS, **{field: PARTS[field] + "x"})) != fpm.compute_fingerprint(PARTS)


def test_case_and_spaces_in_a_part_do_not_matter_but_hostname_is_not_a_part():
    assert fpm.compute_fingerprint(dict(PARTS, machine_id=" " + PARTS["machine_id"].upper() + " ")) == fpm.compute_fingerprint(PARTS)
    assert fpm.compute_fingerprint(dict(PARTS, hostname="FRONT-DESK")) == fpm.compute_fingerprint(PARTS)


@pytest.mark.parametrize("mid", ["", "   ", "abc"])
def test_no_machine_id_means_no_fingerprint(mid):
    with pytest.raises(fpm.FingerprintError):
        fpm.compute_fingerprint(dict(PARTS, machine_id=mid))


def test_collector_runs_here_or_fails_cleanly():
    try:
        parts = fpm.collect_components()
    except Exception as exc:                                                        # pragma: no cover
        pytest.fail(f"collector must not raise: {exc}")
    try:
        assert fpm.is_fingerprint(fpm.device_fingerprint())
    except fpm.FingerprintError:
        assert not parts["machine_id"]            # sandbox without /etc/machine-id: allowed, and then it refuses, never guesses


# ───────────── licence file ─────────────
def _record():
    return {"licence": {"token": "a.b.c", "kid": "k", "device_id": "d", "device_secret": "s" * 43},
            "state": {"last_trusted_time": "2026-11-13T09:00:00Z", "verdict": None}}


def test_store_round_trip_atomic_and_private(tmp_path):
    s = LicenceStore(tmp_path / "license", mac_key_from_secret("secret-one"))
    assert s.load() is None and not s.exists()
    s.save(_record())
    assert s.load()["licence"]["device_secret"] == "s" * 43
    assert [p.name for p in (tmp_path / "license").iterdir()] == ["licence.json"]    # no temp file left behind
    if os.name == "posix":
        assert (s.path.stat().st_mode & 0o777) == 0o600
    s.delete()
    s.delete()
    assert s.load() is None


def test_store_detects_every_kind_of_damage(tmp_path):
    key = mac_key_from_secret("secret-one")
    s = LicenceStore(tmp_path, key)
    s.save(_record())
    good = s.path.read_text()
    for broken in ("", "[]", "{}", good[:-20], good.replace('"kid": "k"', '"kid": "z"')):
        s.path.write_text(broken)
        with pytest.raises(StoreProblem):
            s.load()
    s.path.write_text(good)
    with pytest.raises(StoreProblem):
        LicenceStore(tmp_path, mac_key_from_secret("another-secret")).load()          # SECRET_KEY changed or file from another install
    assert s.load() is not None


# ───────────── transport ─────────────
@pytest.mark.parametrize("url,ok", [("https://license.example.com", True), ("https://license.example.com/", True), ("http://127.0.0.1:8000", True),
                                    ("http://localhost:9", True), ("http://license.example.com", False), ("ftp://x", False), ("", False),
                                    ("https://", False), ("license.example.com", False)])
def test_base_url_rules(url, ok):
    if ok:
        assert tr.validate_base_url(url) == url.rstrip("/")
    else:
        with pytest.raises(tr.TransportError):
            tr.validate_base_url(url)


class _H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        route = self.path
        if route == "/ok":
            out, code, ctype = json.dumps({"echo": json.loads(body)}).encode(), 200, "application/json"
        elif route == "/err":
            out, code, ctype = json.dumps({"error": {"code": "device_limit_reached"}}).encode(), 409, "application/json"
        elif route == "/html":
            out, code, ctype = b"<html>captive portal</html>", 200, "text/html"
        elif route == "/big":
            out, code, ctype = b'{"x":"' + b"a" * 100000 + b'"}', 200, "application/json"
        elif route == "/redir":
            self.send_response(302)
            self.send_header("Location", "http://evil.example/")
            self.end_headers()
            return
        else:
            out, code, ctype = b"{}", 500, "application/json"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


@pytest.fixture()
def http_url():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_http_transport_replies(http_url):
    t = tr.HttpTransport(http_url, timeout=5)
    assert t.post("/ok", {"a": 1}) == tr.Reply(200, {"echo": {"a": 1}})
    assert t.post("/err", {}).status == 409 and t.post("/err", {}).body["error"]["code"] == "device_limit_reached"
    assert t.post("/html", {}) == tr.Reply(200, None)                  # captive portal: not a licence answer
    assert t.post("/big", {}) == tr.Reply(200, None)                   # larger than 64 KB: ignored
    assert t.post("/boom", {}).status == 500
    r = t.post("/redir", {})
    assert r.status == 302 and r.body is None                           # redirects are never followed


def test_http_transport_connection_problems_raise_transport_error():
    t = tr.HttpTransport("http://127.0.0.1:9", timeout=2)               # nothing listens on port 9
    with pytest.raises(tr.TransportError) as e:
        t.post("/x", {"license_key": "SECRET-KEY-TEXT"})
    assert "SECRET-KEY-TEXT" not in str(e.value)
