"""The three services with a scripted fake provider: success, validation, and provider errors mapped to clean answers."""
from __future__ import annotations

import base64
import json

import pytest

from cloud_gateway.vendors.base import HttpResult

from .conftest import PNID, SECRETS, World
from .factory import GEMINI_OK, NETWORK_DOWN, WHATSAPP_OK, meta_error

G, R, W = "generativelanguage.googleapis.com", "api.resend.com", "graph.facebook.com"


def err(r) -> dict:
    return r.json()["error"]


# ---------------------------------------------------------------- bill scan
def test_scan_returns_raw_json_usage_and_cost(world, scan_body):
    r = world.post("/v1/bill-scan", scan_body)
    j = r.json()
    assert r.status_code == 200 and j["model"] == "gemini-3.8-flash" and j["usage"]["in"] == 1200 and j["cost_usd"] is not None and j["fallback_used"] is False
    call = world.http.calls_to(G)[0]
    assert call["headers"]["x-goog-api-key"] == SECRETS["gemini"] and SECRETS["gemini"] not in call["url"]
    sent = json.loads(call["body"])
    assert sent["contents"][0]["parts"][0]["text"].startswith("You read ONE pharmacy wholesaler")
    assert sent["generationConfig"]["responseMimeType"] == "application/json"


def test_scan_uses_fallback_model_when_default_is_busy(world, scan_body):
    world.http.set(G, HttpResult(503, b"{}"), HttpResult(503, b"{}"), HttpResult(503, b"{}"), HttpResult(200, GEMINI_OK))
    j = world.post("/v1/bill-scan", scan_body).json()
    assert j["fallback_used"] is True and j["model"] == "gemini-3.6-flash"


def test_scan_picked_model_has_no_fallback_and_must_be_allowed(world, scan_body):
    assert err(world.post("/v1/bill-scan", {**scan_body, "model": "gemini-evil-9"}))["code"] == "invalid_request"
    world.http.set(G, HttpResult(503, b"{}"))
    r = world.post("/v1/bill-scan", {**scan_body, "model": "gemini-2.5-flash"})
    assert r.status_code == 503 and err(r)["code"] == "vendor_unavailable" and err(r)["details"]["retryable"] is True


@pytest.mark.parametrize("status,code,http_status,retry", [
    (401, "vendor_not_configured", 503, False), (403, "vendor_not_configured", 503, False), (429, "vendor_busy", 503, True),
    (404, "model_unavailable", 502, False), (400, "vendor_rejected", 502, False)])
def test_scan_vendor_errors_are_mapped_and_never_leak_vendor_text(world, scan_body, status, code, http_status, retry):
    world.http.set(G, HttpResult(status, json.dumps({"error": {"message": f"API key {SECRETS['gemini']} invalid for project secret-proj-42"}}).encode()))
    r = world.post("/v1/bill-scan", scan_body)
    assert r.status_code == http_status and err(r)["code"] == code and err(r)["details"]["retryable"] is retry
    assert SECRETS["gemini"] not in r.text and "secret-proj" not in r.text


def test_scan_network_failure(world, scan_body):
    world.http.set(G, NETWORK_DOWN)
    r = world.post("/v1/bill-scan", scan_body)
    assert r.status_code == 503 and err(r)["code"] == "vendor_unavailable" and err(r)["details"]["retryable"] is True


def test_scan_truncated_and_empty(world, scan_body):
    trunc = json.dumps({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{"}]}}]}).encode()
    world.http.set(G, HttpResult(200, trunc))
    assert err(world.post("/v1/bill-scan", scan_body))["code"] == "scan_truncated"
    world.http.set(G, HttpResult(200, json.dumps({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": " "}]}}]}).encode()))
    assert err(world.post("/v1/bill-scan", scan_body))["code"] == "scan_empty"
    world.http.set(G, HttpResult(200, b"not json at all"))
    assert err(world.post("/v1/bill-scan", scan_body))["code"] == "vendor_unavailable"


def test_scan_thinking_variant_retry_on_400(world, scan_body):
    world.http.set(G, HttpResult(400, b"{}"), HttpResult(200, GEMINI_OK))
    r = world.post("/v1/bill-scan", {**scan_body, "model": "gemini-2.5-flash", "thinking": "minimal"})
    assert r.status_code == 200 and len(world.http.calls_to(G)) == 2
    assert "thinkingConfig" in json.loads(world.http.calls_to(G)[0]["body"])["generationConfig"]
    assert "thinkingConfig" not in json.loads(world.http.calls_to(G)[1]["body"])["generationConfig"]


@pytest.mark.parametrize("body,status", [
    ({"image_base64": "!!!not base64!!!"}, 422), ({"image_base64": ""}, 422), ({"image_base64": "AAAA", "mime_type": "application/pdf"}, 422),
    ({"image_base64": "AAAA", "extra": 1}, 422), ({"image_base64": "AAAA", "thinking": "max"}, 422), ({}, 422)])
def test_scan_validation(world, body, status):
    r = world.post("/v1/bill-scan", body)
    assert r.status_code == status and err(r)["code"] == "invalid_request"
    assert "!!!not base64!!!" not in r.text                          # input values are not echoed
    assert not world.http.calls


def test_scan_oversize_photo(world):
    big = base64.b64encode(b"x" * (8 * 1024 * 1024 + 1)).decode()
    r = world.post("/v1/bill-scan", {"image_base64": big})
    assert r.status_code == 413 and err(r)["code"] == "payload_too_large"


def test_request_body_cap_and_content_length_required(world):
    r = world.client.post("/v1/whatsapp/send", content=b"x" * 40_000, headers={**world.headers(), "Content-Type": "application/json"})
    assert r.status_code == 413
    r2 = world.client.post("/v1/whatsapp/send", content=iter([b"{}"]), headers={**world.headers(), "Content-Type": "application/json"})
    assert r2.status_code in (400, 422)                                # chunked upload without Content-Length is refused


def test_scan_not_configured(scan_body):
    w = World({"GATEWAY_GEMINI_API_KEY": ""})
    r = w.post("/v1/bill-scan", scan_body)
    assert r.status_code == 503 and err(r)["code"] == "vendor_not_configured"


# ---------------------------------------------------------------- e-mail
def test_same_caller_email_key_is_distinct_for_two_tenants(world, mail_body):
    assert world.post("/v1/email/send", mail_body).status_code == 200
    tenant = "CL-TEST0002"
    assert world.post("/v1/email/send", mail_body, token=world.token(tenant=tenant), tenant=tenant).status_code == 200
    keys = [call["headers"]["Idempotency-Key"] for call in world.http.calls_to(R)]
    assert len(keys) == 2 and keys[0] != keys[1]


def test_forged_content_length_is_checked_against_stream(world):
    response = world.client.post("/v1/whatsapp/send", content=b"x" * 40000,
                                 headers={**world.headers(), "Content-Type": "application/json", "Content-Length": "2"})
    assert response.status_code == 413


def test_email_sent_through_resend(world, mail_body):
    r = world.post("/v1/email/send", {**mail_body, "from_name": 'Shiv "Pharmacy"\r\n', "reply_to": "shop@example.com",
                                       "headers": {"list-unsubscribe": "<https://x.example/u>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}})
    j = r.json()
    assert r.status_code == 200 and j["status"] == "sent" and j["id"] == "re-msg-0001"
    call = world.http.calls_to(R)[0]
    sent = json.loads(call["body"])
    assert call["headers"]["Authorization"] == "Bearer " + SECRETS["resend"] and len(call["headers"]["Idempotency-Key"]) == 64
    assert sent["from"] == "Shiv Pharmacy <bills@medverse.example>" and sent["to"] == ["customer@example.com"] and sent["reply_to"] == "shop@example.com"
    assert sent["attachments"][0]["filename"] == "INV-1.pdf" and sent["headers"]["List-Unsubscribe"] == "<https://x.example/u>"


@pytest.mark.parametrize("patch", [
    {"to": "not-an-address"}, {"to": "a@b.example\r\nBcc: x@y.example"}, {"to": "a@b.example, c@d.example"}, {"subject": "  "}, {"html": "", "text": ""},
    {"headers": {"X-Evil": "1"}}, {"headers": {"List-Unsubscribe": "<x>\r\nBcc: a@b.example"}}, {"reply_to": "nope"},
    {"attachments": [{"filename": "a.pdf", "content_base64": "@@@"}]}, {"attachments": [{"filename": "", "content_base64": "AAAA"}]}])
def test_email_validation(world, mail_body, patch):
    r = world.post("/v1/email/send", {**mail_body, **patch})
    assert r.status_code == 422 and err(r)["code"] == "invalid_request"
    assert not world.http.calls


def test_email_attachment_limits(world, mail_body):
    big = base64.b64encode(b"x" * (10 * 1024 * 1024 + 1)).decode()
    r = world.post("/v1/email/send", {**mail_body, "attachments": [{"filename": "big.pdf", "content_base64": big}]})
    assert r.status_code == 413
    many = [{"filename": f"{i}.pdf", "content_base64": "AAAA"} for i in range(6)]
    assert world.post("/v1/email/send", {**mail_body, "attachments": many}).status_code == 413


@pytest.mark.parametrize("env,reason", [({"GATEWAY_EMAIL_ENABLED": ""}, "email_off"), ({"GATEWAY_EMAIL_DRY_RUN": "1"}, "dry_run")])
def test_email_off_and_dry_run_are_skips_not_errors(mail_body, env, reason):
    w = World(env)
    r = w.post("/v1/email/send", mail_body)
    assert r.status_code == 200 and r.json()["status"] == "skipped" and r.json()["reason"] == reason and not w.http.calls


def test_email_sandbox_only_mails_the_test_list(world, mail_body):
    r = world.post("/v1/email/send", {**mail_body, "to": "real.customer@pharmacy.example"})
    assert r.json()["status"] == "skipped" and r.json()["reason"] == "sandbox" and not world.http.calls


def test_email_live_mode_in_prod_without_test_list():
    from cloud_gateway.vendors.resend import ResendMailer
    from cloud_gateway.config import load_settings
    s = load_settings({"GATEWAY_ENV": "prod", "GATEWAY_DATABASE_URL": "sqlite://", "GATEWAY_EMAIL_ENABLED": "1", "GATEWAY_RESEND_API_KEY": "x" * 20,
                       "GATEWAY_EMAIL_FROM_ADDRESS": "bills@medverse.example"})
    assert ResendMailer(s, lambda *a: None).mode() == "live"


@pytest.mark.parametrize("status,code,retry,http_status", [
    (429, "vendor_busy", True, 503), (500, "vendor_busy", True, 503), (503, "vendor_busy", True, 503),
    (422, "vendor_rejected", False, 502), (400, "vendor_rejected", False, 502), (401, "vendor_not_configured", False, 503), (403, "vendor_not_configured", False, 503)])
def test_email_vendor_errors(world, mail_body, status, code, retry, http_status):
    world.http.set(R, HttpResult(status, json.dumps({"message": "domain secret-domain.example is not verified, key " + SECRETS["resend"]}).encode()))
    r = world.post("/v1/email/send", mail_body)
    assert r.status_code == http_status and err(r)["code"] == code and err(r)["details"]["retryable"] is retry
    assert "secret-domain" not in r.text and SECRETS["resend"] not in r.text


def test_email_network_down_and_missing_id(world, mail_body):
    world.http.set(R, NETWORK_DOWN)
    assert err(world.post("/v1/email/send", mail_body))["code"] == "vendor_unavailable"
    world.http.set(R, HttpResult(200, b"{}"))
    r = world.post("/v1/email/send", mail_body)
    assert r.status_code == 503 and err(r)["code"] == "vendor_unavailable"         # never "sent" without an id


# ---------------------------------------------------------------- WhatsApp
def test_whatsapp_template_send(world, wa_body):
    r = world.post("/v1/whatsapp/send", wa_body)
    assert r.status_code == 200 and r.json()["status"] == "sent" and r.json()["id"].startswith("wamid.")
    call = world.http.calls_to(W)[0]
    sent = json.loads(call["body"])
    assert call["url"].endswith(f"/{PNID}/messages") and call["headers"]["Authorization"] == "Bearer " + SECRETS["whatsapp"]
    assert sent["type"] == "template" and sent["template"]["name"] == "medverse_invoice" and len(sent["template"]["components"][0]["parameters"]) == 3
    assert SECRETS["whatsapp"] not in call["url"]


def test_whatsapp_tenant_sender_mapping(wa_body):
    w = World({"GATEWAY_WHATSAPP_SENDERS_JSON": json.dumps({"CL-TEST0001": "999888777666555"})})
    w.post("/v1/whatsapp/send", wa_body)
    assert "/999888777666555/messages" in w.http.calls_to(W)[0]["url"]


def test_whatsapp_params_are_cleaned_for_meta(world, wa_body):
    world.post("/v1/whatsapp/send", {**wa_body, "params": ["Shiv\nPharmacy\t", "INV-1", "Rs     540"]})
    ps = [p["text"] for p in json.loads(world.http.calls_to(W)[0]["body"])["template"]["components"][0]["parameters"]]
    assert ps == ["Shiv Pharmacy", "INV-1", "Rs   540"]


@pytest.mark.parametrize("patch", [{"to": "98765"}, {"to": "+919876543210"}, {"kind": "voice"}, {"template": "nope"}, {"params": ["only one"]},
                                   {"kind": "text", "text": ""}, {"kind": "text", "text": "x" * 4001}])
def test_whatsapp_validation(world, wa_body, patch):
    r = world.post("/v1/whatsapp/send", {**wa_body, **patch})
    assert r.status_code == 422 and err(r)["code"] == "invalid_request" and not world.http.calls


@pytest.mark.parametrize("meta_code,status,code,retry", [
    (131047, 400, "whatsapp_window_closed", False), (131026, 400, "recipient_unreachable", False), (132001, 404, "template_unavailable", False),
    (130429, 429, "vendor_busy", True), (190, 401, "vendor_not_configured", False), (1, 500, "vendor_unavailable", True), (100, 400, "vendor_rejected", False)])
def test_whatsapp_errors_are_mapped(world, wa_body, meta_code, status, code, retry):
    world.http.set(W, HttpResult(status, meta_error(meta_code)))
    r = world.post("/v1/whatsapp/send", wa_body)
    assert err(r)["code"] == code and err(r)["details"]["retryable"] is retry
    assert "vendor internal text" not in r.text


def test_whatsapp_free_text_kind_and_not_configured(world):
    r = world.post("/v1/whatsapp/send", {"to": "919876543210", "kind": "text", "text": "Hello"})
    assert r.status_code == 200 and json.loads(world.http.calls_to(W)[0]["body"])["type"] == "text"
    w2 = World({"GATEWAY_WHATSAPP_TOKEN": ""})
    assert err(w2.post("/v1/whatsapp/send", {"to": "919876543210", "kind": "text", "text": "Hello"}))["code"] == "vendor_not_configured"


def test_whatsapp_network_down_dry_run(world, wa_body):
    world.http.set(W, NETWORK_DOWN)
    assert err(world.post("/v1/whatsapp/send", wa_body))["code"] == "vendor_unavailable"
    w = World({"GATEWAY_WHATSAPP_DRY_RUN": "1"})
    assert w.post("/v1/whatsapp/send", wa_body).json()["status"] == "skipped" and not w.http.calls


def test_healthz_has_no_secrets_and_unknown_routes_404(world):
    r = world.client.get("/healthz")
    assert r.status_code == 200 and set(r.json()) == {"status", "version"}
    assert world.client.get("/docs").status_code == 404 and world.client.get("/v1/nothing").status_code == 404
