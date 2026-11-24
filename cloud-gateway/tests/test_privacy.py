"""What is stored, what is logged, and what the repository may contain."""
from __future__ import annotations

import ast
import base64
import json
import logging
import re
import subprocess
import sys
from pathlib import Path

from sqlalchemy import inspect, text

from cloud_gateway.logging_setup import RedactFilter
from cloud_gateway.models import STORED_COLUMNS

from .conftest import IMAGE_B64, SECRETS, TENANT, World
from .factory import NETWORK_DOWN

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "cloud_gateway"


# ---------------------------------------------------------------- storage
def test_the_only_table_and_its_exact_columns(world):
    insp = inspect(world.app.state.engine)
    assert insp.get_table_names() == ["usage_counters"]
    assert tuple(c["name"] for c in insp.get_columns("usage_counters")) == STORED_COLUMNS


def test_stored_rows_hold_counters_only(world, scan_body, mail_body, wa_body):
    token = world.token()
    world.post("/v1/bill-scan", scan_body, token=token)
    world.post("/v1/email/send", mail_body, token=token)
    world.post("/v1/whatsapp/send", wa_body, token=token)
    with world.app.state.engine.connect() as conn:
        rows = conn.execute(text("SELECT * FROM usage_counters")).fetchall()
        dump = json.dumps([[str(c) for c in r] for r in rows])
    assert rows and {r[0] for r in rows} == {TENANT} and {r[1] for r in rows} == {"bill_scan", "email", "whatsapp"}
    for forbidden in (token.split(".")[0], "customer@example.com", "919876543210", IMAGE_B64[:20], "INV-1", "Shiv Pharmacy", "11111111-1111", "22222222-2222",
                      "wamid", "re-msg-0001", "testclient", "127.0.0.1"):
        assert forbidden not in dump


# ---------------------------------------------------------------- logs
class Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(self.format(record))


def test_no_secret_token_recipient_or_content_in_any_log_line(scan_body, mail_body, wa_body):
    cap = Capture()
    cap.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    old = root.level
    root.addHandler(cap)
    root.setLevel(logging.DEBUG)                           # the most verbose level: nothing may leak even there
    try:
        w = World()
        for name in ("", "cloud_gateway"):                  # switch the redaction filter OFF: the lines must be clean by construction, not by scrubbing
            lg = logging.getLogger(name)
            lg.filters = [f for f in lg.filters if not isinstance(f, RedactFilter)]
        for hd in [*root.handlers, cap]:                    # install() also put the filter on every existing handler (it edits the shared record in place)
            hd.filters = [f for f in hd.filters if not isinstance(f, RedactFilter)]
        token = w.token()
        w.post("/v1/bill-scan", scan_body, token=token)
        w.post("/v1/email/send", mail_body, token=token)
        w.post("/v1/whatsapp/send", wa_body, token=token)
        w.post("/v1/bill-scan", {"image_base64": "!!"}, token=token)                                   # validation error
        w.client.post("/v1/bill-scan", json=scan_body, headers={"Authorization": "Bearer " + token + "x", "X-Medverse-Tenant": TENANT})   # bad signature
        w.http.set("api.resend.com", NETWORK_DOWN)
        w.post("/v1/email/send", mail_body, token=token)                                               # provider down
        w.http.set("graph.facebook.com", RuntimeError("boom with " + SECRETS["whatsapp"]))
        w.post("/v1/whatsapp/send", wa_body, token=token)                                              # unexpected exception carrying a secret
    finally:
        root.removeHandler(cap)
        root.setLevel(old)
    text_ = "\n".join(cap.lines)
    assert "req " in text_ and "tenant=" + TENANT in text_                         # the log is not empty
    payload_b64 = token.split(".")[1]
    for forbidden in (*SECRETS.values(), token, token.split(".")[2], payload_b64, "customer@example.com", "919876543210", IMAGE_B64, "Your bill INV-1",
                      "Shiv Pharmacy", "Rs 540", "11111111-1111", "22222222-2222", "boom with"):
        assert forbidden not in text_, forbidden


def test_redact_filter_is_a_second_wall():
    f = RedactFilter([SECRETS["resend"]])
    jws = "aaaaaaaaaaaaaaaa.bbbbbbbbbbbbbbbb.cccccccccccccccc"
    s = f.scrub(f"key {SECRETS['resend']} auth Bearer abcdefgh12345678 token {jws} g AIzaSyABCDEFGHIJKLMNOPQRSTUV m EAA{'z' * 40} blob {'A' * 300}")
    for bad in (SECRETS["resend"], "abcdefgh12345678", jws, "AIzaSyABCDEF", "EAAzzzz", "A" * 300):
        assert bad not in s
    rec = logging.LogRecord("x", logging.ERROR, "f", 1, "failed %s", (SECRETS["gemini"],), exc_info=None)
    RedactFilter([SECRETS["gemini"]]).filter(rec)
    assert SECRETS["gemini"] not in rec.getMessage()


def test_settings_repr_and_safe_dict_hide_secrets(world):
    shown = repr(world.settings) + json.dumps(world.settings.safe_dict())
    for secret in SECRETS.values():
        assert secret not in shown


def test_unhandled_exception_answer_has_no_details(world, wa_body):
    world.http.set("graph.facebook.com", RuntimeError("secret " + SECRETS["whatsapp"]))
    r = world.post("/v1/whatsapp/send", wa_body)
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error" and SECRETS["whatsapp"] not in r.text


# ---------------------------------------------------------------- repository hygiene
def _py_files():
    return [p for p in ROOT.rglob("*.py") if ".venv" not in p.parts and "__pycache__" not in p.parts]


def test_no_import_from_backend_or_license_server():
    bad = []
    for p in PKG.rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            bad += [f"{p.name}: {n}" for n in names if n.split(".")[0] in ("app", "license_server", "backend")]
    assert bad == []


def test_runtime_import_does_not_load_other_projects():
    code = "import sys, cloud_gateway.main; print(sorted(m for m in sys.modules if m.split('.')[0] in ('app','license_server')))"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    assert out == "[]"


def test_verify_py_is_an_exact_copy_of_the_licence_server_one():
    other = ROOT.parent / "license-server" / "license_server" / "verify.py"
    if not other.exists():
        import pytest
        pytest.skip("license-server/ is not next to cloud-gateway/")
    assert (PKG / "verify.py").read_bytes() == other.read_bytes()


def test_no_private_key_or_vendor_key_in_the_project():
    patterns = [re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), re.compile(r"AIza[0-9A-Za-z_-]{30,}"), re.compile(r"\bre_[A-Za-z0-9]{24,}\b"),
                re.compile(r"\bEAA[A-Za-z0-9]{40,}\b")]
    hits = []
    for p in ROOT.rglob("*"):
        if p.is_file() and ".venv" not in p.parts and "__pycache__" not in p.parts and p.suffix in (".py", ".json", ".md", ".ini", ".txt", ".example", ".toml", ""):
            if p.name in ("test_privacy.py", "conftest.py"):             # conftest holds FAKE sentinel keys on purpose
                continue
            body = p.read_text(encoding="utf-8", errors="ignore")
            hits += [f"{p.relative_to(ROOT)}: {pat.pattern[:20]}" for pat in patterns if pat.search(body)]
    assert hits == []
    assert not list((ROOT / "keys").glob("*private*")) and not list(ROOT.rglob(".env"))


def test_the_shipped_key_file_has_only_public_material():
    doc = json.loads((ROOT / "keys" / "license_public_keys.json").read_text())
    assert doc["purpose"] == "licence"
    assert all(set(k) <= {"kid", "alg", "public_key_b64", "status", "note"} for k in doc["keys"])
    assert all(len(base64.b64decode(k["public_key_b64"])) == 32 for k in doc["keys"])


def test_only_the_adapters_may_call_a_provider():
    """Provider URLs appear only in vendors/*.py; main.py never builds a provider request."""
    urls = re.compile(r"generativelanguage\.googleapis|api\.resend\.com|graph\.facebook\.com")
    offenders = [p.name for p in PKG.rglob("*.py") if urls.search(p.read_text(encoding="utf-8")) and p.parent.name != "vendors"]
    assert offenders == []


def test_alembic_migration_creates_the_same_table(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine
    db = tmp_path / "m.db"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "head")
    insp = inspect(create_engine(f"sqlite:///{db}"))
    assert tuple(c["name"] for c in insp.get_columns("usage_counters")) == STORED_COLUMNS
    assert set(insp.get_pk_constraint("usage_counters")["constrained_columns"]) == {"tenant_id", "endpoint", "period", "period_start"}
    command.downgrade(cfg, "base")


def test_config_errors_are_plain(world):
    import pytest
    from cloud_gateway.config import ConfigError, load_settings
    with pytest.raises(ConfigError):
        load_settings({})
    with pytest.raises(ConfigError):
        load_settings({"GATEWAY_DATABASE_URL": "sqlite://", "GATEWAY_LIMITS_JSON": json.dumps({"nope": [1, 2, 3]})})
    with pytest.raises(ConfigError):
        load_settings({"GATEWAY_DATABASE_URL": "sqlite://", "GATEWAY_LIMITS_JSON": json.dumps({"email": [1, -2, 3]})})
    with pytest.raises(ConfigError):
        load_settings({"GATEWAY_DATABASE_URL": "sqlite://", "GATEWAY_ENV": "staging"})
