"""Independence from backend/ and license-server (static scan + runtime import check), no secrets in the repo, configuration rules."""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from sync_server.config import ConfigError, load_settings

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_ROOTS = {"app", "backend", "license_server", "scripts"}


def py_files():
    return [p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts and ".venv" not in p.parts]


def test_nothing_is_imported_from_the_desktop_backend_or_the_licence_server():
    bad = []
    for p in py_files():
        if "tests" in p.parts and p.name == "test_tokens.py":
            continue                                      # loads license_server/verify.py BY PATH (no import) to prove the domain separation
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            bad += [(str(p.relative_to(ROOT)), n) for n in names if n.split(".")[0] in FORBIDDEN_ROOTS]
    assert bad == []


def test_importing_the_server_loads_no_backend_or_licence_module():
    code = "import sys, sync_server.main, sync_server.cli; bad=[m for m in sys.modules if m.split('.')[0] in ('app','license_server','backend')]; print(bad); sys.exit(1 if bad else 0)"
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_private_key_material_or_secret_files_are_in_the_project():
    for p in ROOT.rglob("*"):
        if p.is_dir() or "__pycache__" in p.parts or ".venv" in p.parts:
            continue
        rel = str(p.relative_to(ROOT))
        assert not p.name.endswith((".pem", ".key", ".seed", ".env")) and p.name != ".env", rel
        if p.suffix in (".py", ".json", ".md", ".txt", ".ini"):
            text = p.read_text(encoding="utf-8", errors="ignore")
            assert "BEGIN " + "PRIVATE KEY" not in text and "BEGIN OPENSSH " + "PRIVATE KEY" not in text, rel
    for p in (ROOT / "keys").glob("*"):
        if p.name == "README.md":
            continue
        assert p.suffix == ".json" and "private" not in p.read_text().lower().replace("must not contain", ""), p


def test_the_server_never_asks_for_a_private_key():
    from sync_server import config
    src = Path(config.__file__).read_text()
    assert not any(w in src.upper() for w in ("SIGNING_KEY", "PRIVATE_KEY", "_SEED", "KMS", "SECRET_ID"))        # no setting that would load a private key


def _env(**kw):
    base = {"SYNC_DATABASE_URL": "postgresql://x", "SYNC_DEVICE_KEYS_FILE": "/k.json", "SYNC_ENV": "test"}
    base.update(kw)
    return base


def test_settings_defaults_are_decision_c_and_bad_values_stop_the_start():
    s = load_settings(_env())
    assert (s.limits.max_event_bytes, s.limits.max_batch_events, s.limits.max_batch_bytes, s.limits.max_pull_page) == (262144, 500, 5242880, 500)
    assert s.ops_keys_file is None and s.docs_enabled is False and "postgresql://x" not in repr(s) and "x" not in s.safe_dict().get("database_url", "")
    for bad in ({"SYNC_DATABASE_URL": ""}, {"SYNC_DEVICE_KEYS_FILE": ""}, {"SYNC_ENV": "staging"}, {"SYNC_MAX_BATCH_EVENTS": "0"}, {"SYNC_MAX_BATCH_EVENTS": "abc"},
                {"SYNC_MAX_EVENT_BYTES": "999999999", "SYNC_MAX_BATCH_BYTES": "2000"}):
        with pytest.raises(ConfigError):
            load_settings(_env(**bad))
    assert load_settings(_env(SYNC_ENV="prod", SYNC_DOCS="1")).docs_enabled is False                      # the API docs page is never on in prod


def test_a_prod_server_refuses_dev_keys(tmp_path, key_files):
    from sync_server.main import create_app
    from sync_server.db import make_engine
    s = load_settings(_env(SYNC_ENV="prod", SYNC_DEVICE_KEYS_FILE=str(key_files["device_file"])))
    with pytest.raises(ConfigError, match="prod"):
        create_app(s, engine=make_engine("sqlite://"))


def test_health_endpoint(env_sqlite):
    r = env_sqlite.client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.headers["cache-control"] == "no-store"
    assert env_sqlite.client.get("/docs").status_code == 404 and env_sqlite.client.get("/openapi.json").status_code == 404
