"""
WhatsApp Cloud API plumbing: webhook signature check, token encryption, sending a text, checking a token.

Meta facts this relies on (verified against Meta's docs, Oct 2026):
  * Webhook POSTs carry `X-Hub-Signature-256: sha256=<hex>` = HMAC-SHA256(app secret, RAW body). One app secret for the
    whole platform (our Meta app), not one per shop.
  * Sending: POST https://graph.facebook.com/<version>/<phone_number_id>/messages with `Authorization: Bearer <token>`.
    A free-form text is only allowed inside the 24 h customer-service window opened by the customer's own message,
    which is exactly the enquiry-bot case. Since 2026-10-01 Meta bills each such reply (priced like a utility message).

Uses urllib (like core/gemini_ocr.py) so no new runtime HTTP dependency. Tests monkeypatch `send_text` /
`fetch_phone_number`; nothing here is called by a test with a real network.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request
import uuid

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

logger = logging.getLogger("billing.whatsapp")
if not logger.handlers:   # uvicorn does not print app INFO logs by default; the bot's progress must be visible in the terminal
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s WHATSAPP %(levelname)s: %(message)s"))
    logger.addHandler(_h)
    logger.setLevel(logging.INFO)
    logger.propagate = False

GRAPH_BASE = "https://graph.facebook.com"


class WhatsAppError(Exception):
    """A readable message safe to show to the shop owner (never contains a token)."""


# ── webhook signature ───────────────────────────────────────────────────────

def verify_signature(raw_body: bytes, header: str | None) -> bool:
    secret = settings.whatsapp_app_secret
    if not secret or not header or not header.startswith("sha256="):
        return False   # no secret configured = fail closed
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256="):].strip())


def verify_token_matches(candidate: str | None) -> bool:
    expected = settings.whatsapp_verify_token
    return bool(expected) and bool(candidate) and hmac.compare_digest(expected, candidate)


# ── token at rest ───────────────────────────────────────────────────────────

def _fernet() -> Fernet:
    source = settings.whatsapp_token_key or f"whatsapp-token:{settings.secret_key}"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(source.encode()).digest()))


def encrypt_token(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def decrypt_token(blob: str | None) -> str | None:
    if not blob:
        return None
    try:
        return _fernet().decrypt(blob.encode()).decode()
    except InvalidToken:
        logger.error("Stored WhatsApp token cannot be decrypted (SECRET_KEY / WHATSAPP_TOKEN_KEY changed?)")
        return None


# ── Graph API calls ─────────────────────────────────────────────────────────

def _graph(method: str, path: str, token: str, payload: dict | None = None) -> dict:
    url = f"{GRAPH_BASE}/{settings.whatsapp_graph_version}/{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=settings.whatsapp_timeout_seconds) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        message = f"Meta rejected the request (HTTP {e.code})."
        try:
            err = json.loads(e.read().decode()).get("error", {})
            if err.get("message"):
                message = f"Meta: {err['message']}" + (f" (code {err['code']})" if err.get("code") else "")
        except Exception:
            pass
        raise WhatsAppError(message) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise WhatsAppError(f"Could not reach Meta: {getattr(e, 'reason', e)}") from None


def send_text(token: str, phone_number_id: str, to: str, body: str, reply_to: str | None = None) -> str:
    """Send one free-form text. Returns Meta's message id. Dry-run mode only logs."""
    if settings.is_desktop:        # a desktop build never calls Meta itself; invoices / reminders use send_via_gateway()
        raise WhatsAppError("WhatsApp is sent through the Medverse cloud on this installation; direct sending is switched off.")
    if settings.whatsapp_dry_run:
        logger.info("WHATSAPP DRY RUN -> %s: %s", to, body)
        return f"dryrun-{uuid.uuid4().hex[:12]}"
    payload = {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": to,
        "type": "text", "text": {"preview_url": False, "body": body},
    }
    if reply_to:
        payload["context"] = {"message_id": reply_to}
    result = _graph("POST", f"{phone_number_id}/messages", token, payload)
    msgs = result.get("messages") or []
    return (msgs[0].get("id") if msgs else None) or f"unknown-{uuid.uuid4().hex[:12]}"


def fetch_phone_number(token: str, phone_number_id: str) -> dict:
    """Proves the token really has access to this number (stops a shop claiming someone else's phone_number_id)."""
    info = _graph("GET", f"{phone_number_id}?fields=id,display_phone_number,verified_name", token)
    if str(info.get("id")) != str(phone_number_id):
        raise WhatsAppError("Meta returned a different phone number id than the one entered.")
    return info


# ── desktop modes: WhatsApp goes through the Medverse cloud gateway (S3d). No Meta token exists on a desktop. ────

def send_via_gateway(to: str, *, template: str, params: list[str]) -> str:
    """Send a pre-approved template (needs no open 24 h window, so it works without the inbound webhook). Returns the message id.
    Raises WhatsAppError with a text that is safe to show to the shop owner."""
    from app.gateway.client import GatewayError
    from app.gateway.factory import get_client

    try:
        out = get_client().send_whatsapp({"to": to, "kind": "template", "template": template, "params": [str(p) for p in params]})
    except GatewayError as e:
        logger.warning("gateway WhatsApp refused: %s", e.code)
        raise WhatsAppError(e.quota_text()) from None
    if out.get("status") == "skipped":
        raise WhatsAppError(str(out.get("message") or "Nothing was sent."))
    return str(out.get("id") or f"unknown-{uuid.uuid4().hex[:12]}")
