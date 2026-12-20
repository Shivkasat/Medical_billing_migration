"""Desktop side of the cloud gateway (S3d). REAL: licence server (S3a), licence client (S3b), cloud gateway (S3d) in-process, Ed25519 signing.
FAKE: Google / Resend / Meta HTTP and the network. Windows, real AWS, the real vendors and a real HTTPS gateway are NOT covered here."""
from __future__ import annotations

import ast
import dataclasses
import hashlib
import json
import logging
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app import config as app_config
from app.core import email_provider as ep
from app.core import gemini_ocr, reminders as rem
from app.core import whatsapp as wa
from app.core.gemini_ocr import ScanError
from app.gateway import factory
from app.gateway.client import GatewayClient, GatewayError
from app.licensing.manager import LicenceManager
from app.routers import notifications as nr
from tests import licence_harness as h
from tests.gateway_harness import HAVE_GATEWAY, SECRETS, Gateway, HttpResult, NetworkError, b64, png_bytes

needs_servers = pytest.mark.skipif(not (h.HAVE_SERVER and HAVE_GATEWAY), reason="license-server/ and cloud-gateway/ must sit next to backend/")
APP = Path(__file__).resolve().parents[1] / "app"
VENDOR_ENV = {"GEMINI_API_KEY": SECRETS["gemini"], "RESEND_API_KEY": SECRETS["resend"], "WHATSAPP_VERIFY_TOKEN": "verify-tok-123456",
              "WHATSAPP_APP_SECRET": "app-secret-123456", "WHATSAPP_TOKEN_KEY": "token-key-123456", "RESEND_WEBHOOK_SECRET": "whsec_abcdefgh123456"}
VENDOR_ATTRS = ("gemini_api_key", "resend_api_key", "whatsapp_app_secret", "whatsapp_verify_token", "whatsapp_token_key", "resend_webhook_secret")


# ═══════════════════════════ acceptance: no vendor key is read in desktop modes (grep + runtime) ═══════════════════════════
@pytest.mark.parametrize("mode", ["single", "lan_server", "lan_client", "sync"])
def test_vendor_env_is_ignored_in_every_desktop_mode(monkeypatch, mode):
    for k, v in VENDOR_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("DEPLOY_MODE", mode)
    monkeypatch.setenv("MEDVERSE_GATEWAY_URL", "https://gateway.test/")
    s = app_config._load()
    assert [getattr(s, a) for a in VENDOR_ATTRS] == [""] * 6
    assert s.gateway_url == "https://gateway.test"


def test_cloud_mode_still_reads_the_vendor_env(monkeypatch):
    for k, v in VENDOR_ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("DEPLOY_MODE", raising=False)
    monkeypatch.setenv("MEDVERSE_GATEWAY_URL", "https://gateway.test")
    s = app_config._load()
    assert (s.gemini_api_key, s.resend_api_key, s.whatsapp_app_secret) == (SECRETS["gemini"], SECRETS["resend"], "app-secret-123456")
    assert s.gateway_url == ""                                   # a cloud install never talks to the gateway


def test_grep_vendor_env_names_appear_only_inside_vendor_env_calls():
    names = re.compile(r"""["'](GEMINI_API_KEY|RESEND_API_KEY|WHATSAPP_VERIFY_TOKEN|WHATSAPP_APP_SECRET|WHATSAPP_TOKEN_KEY|RESEND_WEBHOOK_SECRET)["']""")
    bad, seen = [], 0
    for p in APP.rglob("*.py"):
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if names.search(line):
                seen += 1
                if not (p.name == "config.py" and "_vendor_env(mode," in line):
                    bad.append(f"{p.relative_to(APP)}:{n}")
    assert seen == 6 and bad == []


# functions that may mention a vendor setting without a desktop guard: they run only for a cloud request or they fail closed on the blank value
_FAIL_CLOSED = {"verify_signature", "verify_token_matches", "verify_webhook_signature", "_fernet", "_gemini_post"}


def test_every_read_of_a_vendor_setting_is_behind_a_desktop_guard_or_fails_closed():
    """AST proof: in every function that reads a vendor key setting, an `is_desktop` check comes before the read (the desktop branch returns or
    raises first), unless the function is on the short fail-closed list above (it can only see the blank value that config never loads)."""
    pat_attr = set(VENDOR_ATTRS)
    unguarded = []
    for p in APP.rglob("*.py"):
        if p.name == "config.py":
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            reads = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Attribute) and n.attr in pat_attr]
            reads += [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Attribute) and n.attr == "access_token_enc"]
            reads += [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("decrypt_token", "encrypt_token")]
            if not reads or fn.name in _FAIL_CLOSED:
                continue
            guards = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Attribute) and n.attr == "is_desktop"]
            if not guards or min(guards) > min(reads):
                unguarded.append(f"{p.relative_to(APP).as_posix()}:{fn.name}")
    # the ONE cloud-only function left: it is called only from the else branch of the desktop check (next test)
    assert sorted(set(unguarded)) == ["core/reminders.py:_whatsapp_send"]


def test_the_unguarded_helpers_are_only_called_from_cloud_branches():
    src = {p.name: p.read_text(encoding="utf-8") for p in APP.rglob("*.py")}
    # _whatsapp_send (cloud) is called in exactly one place, in the else branch of the desktop check
    body = src["reminders.py"]
    i = body.index("_whatsapp_send_desktop(wdb")
    assert "else:" in body[i:i + 220] and "_whatsapp_send(wdb" in body[i:i + 320]
    assert "wa.settings.is_desktop" in src["whatsapp_invoice.py"] and "wa.settings.is_desktop" in src["whatsapp_bot.py"]


def test_desktop_code_never_imports_the_cloud_projects():
    for p in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not [n for n in names if n.split(".")[0] in ("cloud_gateway", "license_server")], p


@needs_servers
def test_prompt_copy_in_sync_between_desktop_and_gateway():
    from cloud_gateway.vendors import gemini_prompt as gp
    assert gp.PROMPT == gemini_ocr.PROMPT and gp.RESPONSE_SCHEMA == gemini_ocr.RESPONSE_SCHEMA and gp.MODEL_INFO == gemini_ocr.MODEL_INFO


@needs_servers
def test_gateway_verify_py_is_the_same_file_as_the_desktop_copy():
    import ast

    gw = (h.Path(__file__).resolve().parents[2] / "cloud-gateway" / "cloud_gateway" / "verify.py").read_bytes()
    desk = (APP / "licensing" / "verify.py").read_bytes()
    desktop_tree = ast.parse(desk)
    # Owner recovery is intentionally desktop-only; the shared token/keyset
    # verifier must still match the gateway in full, including domain checks.
    desktop_tree.body = [node for node in desktop_tree.body
                         if not (isinstance(node, ast.FunctionDef) and node.name == "verify_owner_recovery")]
    assert ast.dump(ast.parse(gw)) == ast.dump(desktop_tree)


# ═══════════════════════════ fixtures ═══════════════════════════
def desktop_mode(monkeypatch, mode="single"):
    cfg = dataclasses.replace(ep.settings, deploy_mode=mode, gateway_url="https://gateway.test", env="production", email_enabled=False,
                              email_from_name="", email_reply_to="", **{a: "" for a in VENDOR_ATTRS}, email_max_attempts=3)
    for mod in (gemini_ocr, ep, wa, rem, nr):
        monkeypatch.setattr(mod, "settings", cfg)
    return cfg


@pytest.fixture()
def lic(tmp_path):
    world = h.World(tmp_path)
    licence = world.new_licence()
    desk = world.desktop()
    desk.activate(licence["key"])
    return world, desk, licence


@pytest.fixture()
def gw(lic, monkeypatch):
    world, desk, _ = lic
    desktop_mode(monkeypatch)
    g = Gateway(world, desk).install()
    yield g
    factory.install(None)


def mail(to="cust@example.com", **kw):
    return ep.OutgoingEmail(to=to, subject="Your bill INV-1", html="<p>Hi</p>", text="Hi", attachments=[ep.Attachment("INV-1.pdf", b"%PDF-1.4 x")],
                            idempotency_key="inv:1:abc", **kw)


def scan():
    return gemini_ocr.scan_bill(png_bytes(), "image/png")


# ═══════════════════════════ valid path ═══════════════════════════
@needs_servers
def test_scan_through_the_gateway_returns_the_normal_shape(gw):
    bill, info = scan()
    assert bill["supplier_name"] == "JAJU AGENCIES" and bill["invoice_no"] == "INV-7" and bill["items"][0]["item_name"] == "PARACETAMOL 500"
    assert info["model"] == "gemini-3.8-flash" and info["usage"]["in"] == 1200 and set(info) >= {"model", "thinking", "fallback_used", "seconds", "usage", "cost_usd"}
    sent = gw.transport.calls[-1]
    assert sent["headers"]["Authorization"].startswith("Bearer ") and sent["headers"]["X-Medverse-Tenant"] == gw.desk.tenant
    assert set(sent["body"]) == {"image_base64", "mime_type"}                            # the desktop sends a photo, never a prompt or a key
    assert gw.providers.to("generativelanguage.googleapis.com")[0]["headers"]["x-goog-api-key"] == SECRETS["gemini"]


@needs_servers
def test_email_through_the_gateway(gw):
    assert ep.mode() == "live" and ep.is_configured() is True
    assert ep.send(mail()) == "re-desktop-1"
    call = gw.providers.to("api.resend.com")[0]
    sent = json.loads(call["body"])
    assert sent["to"] == ["cust@example.com"] and sent["attachments"][0]["filename"] == "INV-1.pdf"
    assert call["headers"]["Idempotency-Key"] == hashlib.sha256((gw.desk.tenant + "\0inv:1:abc").encode()).hexdigest()
    assert call["headers"]["Authorization"] == "Bearer " + SECRETS["resend"]


@needs_servers
def test_email_skipped_by_the_gateway_becomes_email_skipped(gw):
    with pytest.raises(ep.EmailSkipped) as e:
        ep.send(mail(to="stranger@elsewhere.example"))                                    # gateway sandbox list
    assert e.value.reason == "sandbox"


@needs_servers
def test_whatsapp_template_through_the_gateway(gw):
    assert wa.send_via_gateway("919876543210", template="invoice", params=["Shiv Pharmacy", "INV-1", "Rs 540.00"]) == "wamid.DESKTOP1"
    sent = json.loads(gw.providers.to("graph.facebook.com")[0]["body"])
    assert sent["type"] == "template" and sent["to"] == "919876543210"


@needs_servers
def test_direct_whatsapp_send_text_is_off_on_a_desktop(gw):
    with pytest.raises(wa.WhatsAppError):
        wa.send_text("tok", "123", "919876543210", "hello")
    assert gw.providers.calls == [] and gw.transport.calls == []


@needs_servers
def test_direct_gemini_call_is_off_on_a_desktop(gw):
    with pytest.raises(ScanError):
        gemini_ocr.call_gemini(png_bytes(), "image/png")
    assert gw.providers.calls == []


@needs_servers
def test_model_options_in_desktop_show_one_automatic_choice(gw):
    o = gemini_ocr.model_options()
    assert o["default"] == "auto" and [m["id"] for m in o["models"]] == ["auto"]


# ═══════════════════════════ licence states ═══════════════════════════
@needs_servers
def test_expired_licence_never_reaches_the_gateway(lic, gw):
    world, desk, _ = lic
    world.advance(days=400)
    with pytest.raises(ScanError) as e:
        scan()
    assert e.value.status == 503 and "Licence" in e.value.message
    with pytest.raises(ep.EmailSkipped):
        ep.send(mail())
    with pytest.raises(wa.WhatsAppError) as w:
        wa.send_via_gateway("919876543210", template="invoice", params=["a", "b", "c"])
    assert "paused" in str(w.value) or "licence" in str(w.value).lower()
    assert gw.transport.calls == [] and gw.providers.calls == []


@needs_servers
def test_expired_on_the_gateway_side_is_a_clean_message(lic, gw):
    world, desk, _ = lic
    token, tenant = desk.manager.gateway_credentials()
    world.advance(days=400)                                                              # the gateway clock moves, this desktop still holds the old token
    stale = GatewayClient(transport_factory=lambda: gw.transport, credentials=lambda: (token, tenant))
    factory.install(stale)
    with pytest.raises(ep.EmailError) as e:
        ep.send(mail())
    assert e.value.transient is False and "expired" in e.value.message.lower()


@needs_servers
def test_revoked_licence_stops_cloud_services_after_the_refresh(lic, gw):
    world, desk, licence = lic
    scan()
    assert world.admin("POST", f"/licences/{licence['id']}/revoke", {"reason": "unpaid"}).status_code == 200
    r = desk.manager.refresh()
    assert r.outcome == "verdict"
    calls_before = len(gw.transport.calls)
    with pytest.raises(ScanError) as e:
        scan()
    assert "withdrawn" in e.value.message.lower() or "licence" in e.value.message.lower()
    assert len(gw.transport.calls) == calls_before                                       # not even asked


@needs_servers
def test_revoked_by_the_gateway_denylist_before_the_desktop_knows(lic, monkeypatch, tmp_path):
    world, desk, licence = lic
    desktop_mode(monkeypatch)
    deny = tmp_path / "deny.json"
    deny.write_text(json.dumps({"licences": [desk.manager.status().tenant_id and desk.record()["licence"].get("licence_id", "")]}))
    payload = json.loads(__import__("base64").urlsafe_b64decode(desk.record()["licence"]["token"].split(".")[1] + "=="))
    deny.write_text(json.dumps({"licences": [payload["licence_id"]]}))
    g = Gateway(world, desk, {"GATEWAY_DENYLIST_FILE": str(deny)}).install()
    try:
        with pytest.raises(ep.EmailError) as e:
            ep.send(mail())
        assert e.value.transient is False and "withdrawn" in e.value.message.lower() or "blocked" in e.value.message.lower() or "licence" in e.value.message.lower()
    finally:
        factory.install(None)


@needs_servers
def test_wrong_tenant_is_refused(lic, gw):
    world, desk, _ = lic
    token, _tenant = desk.manager.gateway_credentials()
    factory.install(GatewayClient(transport_factory=lambda: gw.transport, credentials=lambda: (token, "CL-NOTMYSHOP")))
    with pytest.raises(ep.EmailError) as e:
        ep.send(mail())
    assert e.value.transient is False and "different shop" in e.value.message


@needs_servers
def test_unknown_key_id(lic, monkeypatch):
    world, desk, _ = lic
    desktop_mode(monkeypatch)
    from cloud_gateway.keys import KeySet as GwKeySet
    other = h.Ed25519PrivateKey.generate()
    from license_server.keys import EnvSigner
    foreign = GwKeySet("test", {"some-other-kid": EnvSigner("some-other-kid", other).public_key_raw()}, "some-other-kid")
    g = Gateway(world, desk, keyset=foreign).install()
    try:
        with pytest.raises(ScanError) as e:
            scan()
        assert "could not be verified" in e.value.message or e.value.status in (502, 503)
        with pytest.raises(ep.EmailError) as m:
            ep.send(mail())
        assert m.value.transient is False and "could not be verified" in m.value.message
    finally:
        factory.install(None)


@needs_servers
def test_tampered_token_in_transit(gw):
    def tamper(method, path, body, headers):
        head, payload, sig = headers["Authorization"].split(" ", 1)[1].split(".")
        return body, {**headers, "Authorization": "Bearer " + ".".join([head, payload, ("A" if sig[0] != "A" else "B") + sig[1:]])}
    gw.transport.before = tamper
    with pytest.raises(ep.EmailError) as e:
        ep.send(mail())
    assert e.value.transient is False and "could not be verified" in e.value.message
    assert gw.providers.calls == []


@needs_servers
def test_stale_token_triggers_one_refresh_then_works(lic, gw):
    world, desk, _ = lic
    world.advance(hours=80)                                                             # older than the gateway's 72 h limit, licence itself still valid
    old = desk.record()["licence"]["token"]
    assert ep.send(mail()) == "re-desktop-1"
    assert desk.record()["licence"]["token"] != old                                      # the desktop refreshed the licence by itself


@needs_servers
def test_stale_token_and_licence_server_down_is_transient(lic, gw):
    world, desk, _ = lic
    world.advance(hours=80)
    world.transport.down = True                                                         # licence server unreachable too
    with pytest.raises(ep.EmailError) as e:
        ep.send(mail())
    assert e.value.transient is True and "refreshed" in e.value.message


# ═══════════════════════════ quota / rate limit ═══════════════════════════
@needs_servers
def test_quota_exceeded_messages(lic, monkeypatch):
    world, desk, _ = lic
    desktop_mode(monkeypatch)
    g = Gateway(world, desk, {"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 1, 100], "email": [50, 1, 100], "whatsapp": [50, 1, 100]})}).install()
    try:
        scan()
        with pytest.raises(ScanError) as e:
            scan()
        assert e.value.status == 429 and "limit" in e.value.message.lower() and e.value.retryable is False
        assert ep.send(mail()) == "re-desktop-1"
        with pytest.raises(ep.EmailError) as m:
            ep.send(mail())
        assert m.value.transient is False and "limit 1 per day" in m.value.message and "resets" in m.value.message
        wa.send_via_gateway("919876543210", template="invoice", params=["a", "b", "c"])
        with pytest.raises(wa.WhatsAppError) as w:
            wa.send_via_gateway("919876543210", template="invoice", params=["a", "b", "c"])
        assert "limit" in str(w.value)
    finally:
        factory.install(None)


@needs_servers
def test_rate_limit_is_transient_for_the_email_queue(lic, monkeypatch):
    world, desk, _ = lic
    desktop_mode(monkeypatch)
    g = Gateway(world, desk, {"GATEWAY_LIMITS_JSON": json.dumps({"email": [1, 100, 1000]})}).install()
    try:
        ep.send(mail())
        with pytest.raises(ep.EmailError) as e:
            ep.send(mail())
        assert e.value.transient is True and e.value.status == 429
    finally:
        factory.install(None)


# ═══════════════════════════ internet / gateway down ═══════════════════════════
@needs_servers
def test_gateway_down_gives_clear_messages_and_local_billing_is_unaffected(lic, gw):
    world, desk, _ = lic
    gw.transport.down = True
    with pytest.raises(ScanError) as s:
        scan()
    assert s.value.status == 503 and "Internet" in s.value.message and "baaki billing normal" in s.value.message and s.value.retryable
    with pytest.raises(ep.EmailError) as e:
        ep.send(mail())
    assert e.value.transient is True and "Billing is not affected" in e.value.message
    with pytest.raises(wa.WhatsAppError) as w:
        wa.send_via_gateway("919876543210", template="invoice", params=["a", "b", "c"])
    assert "Billing is not affected" in str(w.value)
    st = desk.status()                                                                   # the licence (hence local billing) is untouched
    assert st.writable is True and st.state == "valid"


@needs_servers
def test_non_json_or_5xx_from_the_load_balancer_is_a_bad_response(gw):
    gw.transport.after = lambda r: type(r)(502, None)
    with pytest.raises(ep.EmailError) as e:
        ep.send(mail())
    assert e.value.transient is True


@needs_servers
def test_gateway_url_not_set(lic, monkeypatch):
    world, desk, _ = lic
    cfg = desktop_mode(monkeypatch)
    factory.install(None)
    monkeypatch.setattr(factory, "settings", dataclasses.replace(cfg, gateway_url=""))
    assert ep.is_configured() is False and ep.mode() == "off"
    with pytest.raises(ScanError) as s:
        scan()
    assert "MEDVERSE_GATEWAY_URL" in s.value.message and s.value.status == 503
    with pytest.raises(ep.EmailSkipped):
        ep.send(mail())


@needs_servers
def test_plain_http_gateway_address_is_refused(monkeypatch):
    from app.gateway.client import validate_base_url
    for bad in ("http://gateway.example.com", "ftp://x.example", "gateway.example.com", ""):
        with pytest.raises(GatewayError):
            validate_base_url(bad)
    assert validate_base_url("http://127.0.0.1:8490/") == "http://127.0.0.1:8490"
    assert validate_base_url("https://gateway.example.com/") == "https://gateway.example.com"


# ═══════════════════════════ vendor errors become clean messages ═══════════════════════════
@needs_servers
@pytest.mark.parametrize("status,needle", [(429, "busy"), (503, "busy"), (401, "not available")])
def test_vendor_errors_are_clean_and_never_leak_the_vendor_text(gw, status, needle):
    gw.providers.set("api.resend.com", HttpResult(status, json.dumps({"message": "domain secret-domain.example key " + SECRETS["resend"]}).encode()))
    with pytest.raises(ep.EmailError) as e:
        ep.send(mail())
    assert needle in e.value.message.lower() and "secret-domain" not in e.value.message and SECRETS["resend"] not in e.value.message
    gw.providers.set("generativelanguage.googleapis.com", HttpResult(status, b"{}"))
    with pytest.raises(ScanError) as s:
        scan()
    assert SECRETS["gemini"] not in s.value.message


@needs_servers
def test_scan_truncated_message_and_status(gw):
    trunc = json.dumps({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{"}]}}]}).encode()
    gw.providers.set("generativelanguage.googleapis.com", HttpResult(200, trunc))
    with pytest.raises(ScanError) as e:
        scan()
    assert e.value.status == 422 and "2 photo" in e.value.message


@needs_servers
def test_whatsapp_window_closed_and_unreachable_are_plain_text(gw):
    gw.providers.set("graph.facebook.com", HttpResult(400, json.dumps({"error": {"code": 131026, "message": "secret vendor text"}}).encode()))
    with pytest.raises(wa.WhatsAppError) as e:
        wa.send_via_gateway("919876543210", template="invoice", params=["a", "b", "c"])
    assert "cannot receive" in str(e.value) and "secret vendor" not in str(e.value)


# ═══════════════════════════ queued e-mail keeps its retry logic ═══════════════════════════
@needs_servers
def test_reminder_email_queue_retries_when_the_gateway_is_down_then_sends(lic, gw, client, db, make_tenant):
    from tests.test_email_reminders import NOW, _campaign, _email, _login, _sale, _worker
    from app.models.notifications import NotificationLog, ReminderRecipient
    a, _ = make_tenant()
    _sale(db, a, phone="111")
    _email(db, a, "111")
    _login(client)
    assert _campaign(client, ["111"]).status_code in (200, 201)
    gw.transport.down = True
    _worker()
    db.expire_all()
    r = db.query(ReminderRecipient).one()
    assert r.status == "pending" and r.attempts == 1 and r.next_attempt_at is not None            # existing backoff, nothing lost
    gw.transport.down = False
    _worker(NOW + timedelta(hours=2))
    db.expire_all()
    assert db.query(ReminderRecipient).one().status == "sent"
    assert db.query(NotificationLog).one().provider_message_id == "re-desktop-1"
    assert len(gw.providers.to("api.resend.com")) == 1


@needs_servers
def test_invoice_email_endpoint_with_gateway_down_reports_failure_but_nothing_else_breaks(lic, gw, client, db, make_tenant):
    from tests.test_email_reminders import _login, _sale
    a, _ = make_tenant()
    s = _sale(db, a, total=1000, paid=400)
    _login(client)
    gw.transport.down = True
    r = client.post(f"/api/email/send-invoice/{s.id}", json={"to": "cust@example.com"}).json()
    assert r["sent"] is False and r["status"] == "failed" and "Billing is not affected" in r["message"]
    gw.transport.down = False
    r2 = client.post(f"/api/email/send-invoice/{s.id}", json={"to": "cust@example.com"}).json()
    assert r2["sent"] is True and r2["status"] == "sent"


@needs_servers
def test_email_config_and_validate_in_desktop(lic, gw, client, db, make_tenant):
    from tests.test_email_reminders import _login
    make_tenant()
    _login(client)
    c = client.get("/api/email/config").json()
    assert c["mode"] == "live" and c["configured"] is True and c["webhook_ready"] is False
    v = client.post("/api/email/config/validate", json={}).json()
    assert [x["name"] for x in v["checks"]] == ["Medverse cloud address set and licence active"] and v["checks"][0]["ok"] is True


# ═══════════════════════════ WhatsApp flows on a desktop ═══════════════════════════
@needs_servers
def test_whatsapp_settings_cannot_store_a_token_on_a_desktop(lic, gw, client, db, make_tenant):
    from tests.test_email_reminders import _login
    from app.models.whatsapp import WhatsAppConnection
    make_tenant()
    _login(client)
    r = client.put("/api/whatsapp/settings", json={"phone_number_id": "123456789012345", "access_token": "EAAxxxxxxxxxxxxxxxxxxxx", "is_enabled": True})
    assert r.status_code == 409 and "Medverse cloud" in json.dumps(r.json())
    assert db.query(WhatsAppConnection).count() == 0
    g = client.get("/api/whatsapp/settings").json()
    assert g["platform"]["managed_by_gateway"] is True and g["platform"]["ready"] is False and g["connection"]["has_token"] is False


@needs_servers
def test_whatsapp_webhook_is_closed_on_a_desktop(lic, gw, client, make_tenant):
    r = client.post("/api/whatsapp/webhook", content=b"{}", headers={"X-Hub-Signature-256": "sha256=" + "0" * 64})
    assert r.status_code == 403
    assert client.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}).status_code in (403, 404, 400)


@needs_servers
def test_send_invoice_on_whatsapp_uses_a_template_without_a_connection_or_window(lic, gw, client, db, make_tenant):
    from app.core.tenancy import TenantScope
    from app.core.whatsapp_invoice import send_invoice
    from app.models.whatsapp import WhatsAppMessage
    from tests.test_email_reminders import _sale
    a, _ = make_tenant()
    s = _sale(db, a, phone="9876543210", total=540)
    t = TenantScope(db, a.id)
    out = send_invoice(db, t, s)
    db.commit()
    assert out["sent"] is True and out["reason"] == "sent"
    sent = json.loads(gw.providers.to("graph.facebook.com")[0]["body"])
    assert sent["type"] == "template" and sent["to"] == "919876543210"
    params = [p["text"] for p in sent["template"]["components"][0]["parameters"]]
    assert params[0] == "Shop A" and params[1] == s.invoice_no and "540" in params[2]
    assert db.query(WhatsAppMessage).filter_by(outcome="invoice", direction="out").count() == 1
    again = send_invoice(db, t, s)                                                        # double click: the duplicate guard still works
    assert again["sent"] is False and again["reason"] == "already_sent" and len(gw.providers.to("graph.facebook.com")) == 1


@needs_servers
def test_send_invoice_on_whatsapp_gateway_down_message(lic, gw, db, make_tenant):
    from app.core.tenancy import TenantScope
    from app.core.whatsapp_invoice import send_invoice
    from tests.test_email_reminders import _sale
    a, _ = make_tenant()
    s = _sale(db, a, phone="9876543210")
    gw.transport.down = True
    out = send_invoice(db, TenantScope(db, a.id), s)
    assert out["sent"] is False and out["reason"] == "send_failed" and "Billing is not affected" in out["message"]


@needs_servers
def test_whatsapp_reminder_is_a_template_on_a_desktop(lic, gw, client, db, make_tenant):
    from tests.test_email_reminders import _campaign, _login, _sale, _worker
    from app.models.notifications import ReminderRecipient
    a, _ = make_tenant()
    _sale(db, a, phone="9876500001", name="Ravi", total=1000)
    _login(client)
    r = client.post("/api/reminders/campaigns", json={"audience": "selected", "phones": ["9876500001"], "channels": {"whatsapp": True}, "idempotency_key": "wa-key-12345678"})
    assert r.status_code in (200, 201), r.text
    _worker()
    db.expire_all()
    rec = db.query(ReminderRecipient).one()
    assert rec.status == "sent", (rec.status, rec.error, rec.skip_reason)
    params = [p["text"] for p in json.loads(gw.providers.to("graph.facebook.com")[0]["body"])["template"]["components"][0]["parameters"]]
    assert params[0] == "Shop A" and params[1] == "Ravi" and "1,000" in params[2]


# ═══════════════════════════ cloud behaviour unchanged ═══════════════════════════
def test_cloud_scan_and_email_do_not_touch_the_gateway(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("cloud mode must never use the gateway")
    monkeypatch.setattr(factory, "get_client", boom)
    assert ep.settings.is_desktop is False
    monkeypatch.setattr(gemini_ocr, "call_gemini", lambda image, mime, model=None, thinking="default", meta=None: {"supplier_name": "X", "invoice_no": "1", "invoice_date": "2026-01-01", "items": [{"item_name": "A", "qty": 1, "rate": 2, "amount": 2}]})
    bill, info = gemini_ocr.scan_bill(png_bytes(), "image/png")
    assert info["model"] and bill["supplier_name"] == "X"
    cfg = dataclasses.replace(ep.settings, email_enabled=True, resend_api_key="", email_from_address="")
    monkeypatch.setattr(ep, "settings", cfg)
    assert ep.mode() == "sandbox" and ep.is_configured() is False                        # exactly the cloud rules
    assert gemini_ocr.model_options()["default"] == cfg.gemini_model
    assert "Resend" in ep.not_configured_message() or "RESEND_API_KEY" in ep.not_configured_message()


# ═══════════════════════════ secrets in logs ═══════════════════════════
@needs_servers
def test_no_token_secret_or_address_in_any_desktop_or_gateway_log_line(lic, gw, caplog):
    world, desk, _ = lic
    token = desk.record()["licence"]["token"]
    device_secret = desk.record()["licence"]["device_secret"]
    caplog.set_level(logging.DEBUG)
    scan()
    ep.send(mail())
    wa.send_via_gateway("919876543210", template="invoice", params=["Shiv Pharmacy", "INV-1", "Rs 540"])
    gw.transport.down = True
    for fn in (scan, lambda: ep.send(mail())):
        with pytest.raises(Exception):
            fn()
    gw.transport.down = False
    gw.providers.set("api.resend.com", HttpResult(401, b'{"message": "bad key"}'))
    with pytest.raises(ep.EmailError):
        ep.send(mail())
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "gateway" in text.lower()
    for forbidden in (*SECRETS.values(), token, token.split(".")[1], device_secret, "cust@example.com", "919876543210", "Shiv Pharmacy"):
        assert forbidden not in text, forbidden[:12]
