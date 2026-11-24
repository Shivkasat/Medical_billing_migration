"""
Resend e-mail provider (https://resend.com/docs/api-reference/emails/send-email), plain urllib like core/gemini_ocr.py.

Rules this module enforces (callers never have to remember them):
  * The API key is read from settings only, never logged, never returned.
  * A message is "accepted" ONLY when Resend answers 2xx with an id. Anything else raises EmailError - never a fake success.
    "accepted" is NOT "delivered": delivered / bounced / complained arrive later through the webhook (routers/notifications.py).
  * EmailError.transient = True for network errors, timeouts, 429 and 5xx (safe to retry with the same idempotency key);
    False for 4xx like an invalid address or an unverified domain (retrying cannot help).
  * SAFE MODE: when EMAIL_TEST_RECIPIENTS is set, or APP_ENV is not production, mail goes ONLY to the allowed addresses;
    every other recipient raises EmailSkipped. A developer machine can therefore never mail real customers by accident.
  * EMAIL_DRY_RUN=true raises EmailSkipped("dry_run") instead of calling Resend.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from app.config import settings

logger = logging.getLogger("billing.email")

RESEND_URL = "https://api.resend.com/emails"
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


class EmailError(Exception):
    def __init__(self, message: str, transient: bool = False, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.transient = transient
        self.status = status


class EmailSkipped(Exception):
    """Nothing was sent, on purpose (switched off, dry run, safe mode). `reason` is a short code."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass
class Attachment:
    filename: str
    content: bytes


@dataclass
class OutgoingEmail:
    to: str
    subject: str
    html: str
    text: str
    attachments: list[Attachment] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    idempotency_key: str | None = None


def normalize_email(raw: str | None) -> str | None:
    """Trimmed + lower-cased address, or None when it cannot be a deliverable address (also blocks header injection)."""
    v = (raw or "").strip().lower()
    if not v or len(v) > 254 or any(c in v for c in "\r\n\t ,;<>"):
        return None
    return v if _EMAIL_RE.match(v) else None


def mode() -> str:
    """live | sandbox (only allow-listed recipients) | dry_run | off"""
    if settings.is_desktop:        # desktop: the Medverse cloud gateway decides sandbox / dry run / live on its side
        return "live" if is_configured() else "off"
    if not settings.email_enabled:
        return "off"
    if settings.email_dry_run:
        return "dry_run"
    if settings.email_test_recipients or settings.env != "production":
        return "sandbox"
    return "live"


def is_configured() -> bool:
    if settings.is_desktop:
        return _gateway_configured()
    return bool(settings.resend_api_key and normalize_email(settings.email_from_address))


def _sender() -> str:
    name = re.sub(r'[\r\n"<>]', "", settings.email_from_name).strip()
    return f"{name} <{settings.email_from_address}>" if name else settings.email_from_address


def check_can_send(to: str) -> None:
    """Raises EmailSkipped when the current mode forbids mailing `to`. Called before any provider call."""
    if settings.is_desktop:
        if not _gateway_configured():
            raise EmailSkipped("not_configured", not_configured_message())
        return
    m = mode()
    if m == "off":
        raise EmailSkipped("email_off", "Email is switched off (EMAIL_ENABLED is not true on the server).")
    if m == "dry_run":
        raise EmailSkipped("dry_run", "Dry run: nothing was sent (EMAIL_DRY_RUN=true).")
    if not is_configured():
        raise EmailSkipped("not_configured", "Email is not configured on the server (RESEND_API_KEY / EMAIL_FROM_ADDRESS).")
    if m == "sandbox" and to.lower() not in settings.email_test_recipients:
        raise EmailSkipped("sandbox", "Test mode: this address is not in EMAIL_TEST_RECIPIENTS, so nothing was sent.")


def _error_text(body: bytes) -> str:
    try:
        j = json.loads(body.decode("utf-8", "replace"))
        return str(j.get("message") or j.get("error") or "")[:250]
    except Exception:
        return ""


def send(msg: OutgoingEmail) -> str:
    """Returns Resend's message id. Raises EmailSkipped (not sent on purpose) or EmailError (provider / network problem)."""
    if settings.is_desktop:
        return _send_via_gateway(msg)
    to = normalize_email(msg.to)
    if not to:
        raise EmailError("Invalid recipient email address.", transient=False)
    check_can_send(to)

    payload: dict = {"from": _sender(), "to": [to], "subject": msg.subject[:250], "html": msg.html, "text": msg.text}
    if settings.email_reply_to and normalize_email(settings.email_reply_to):
        payload["reply_to"] = settings.email_reply_to
    if msg.headers:
        payload["headers"] = msg.headers
    if msg.attachments:
        payload["attachments"] = [{"filename": a.filename, "content": base64.b64encode(a.content).decode("ascii")} for a in msg.attachments]

    headers = {"Authorization": f"Bearer {settings.resend_api_key}", "Content-Type": "application/json",
               "User-Agent": "shivbilling/1.0"}
    if msg.idempotency_key:
        headers["Idempotency-Key"] = msg.idempotency_key[:256]   # a retry after a timeout cannot become a 2nd email
    req = urllib.request.Request(RESEND_URL, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=settings.email_timeout_seconds) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        detail = _error_text(e.read() or b"")
        transient = e.code == 429 or e.code >= 500
        logger.warning("resend rejected (HTTP %s): %s", e.code, detail)   # never log the key, the body or the address
        raise EmailError(detail or f"Email provider answered HTTP {e.code}.", transient=transient, status=e.code)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        logger.warning("resend unreachable: %s", type(e).__name__)
        raise EmailError("Email provider is temporarily unreachable.", transient=True)
    try:
        mid = str(json.loads(body.decode("utf-8")).get("id") or "")
    except Exception:
        mid = ""
    if not mid:
        raise EmailError("Email provider did not confirm the message.", transient=True)   # never mark as sent without an id
    return mid


def verify_webhook_signature(raw: bytes, headers) -> bool:
    """Resend signs webhooks with Svix: HMAC-SHA256 over '<svix-id>.<svix-timestamp>.<raw body>' with the base64 part of the
    whsec_ secret; header svix-signature = 'v1,<base64>' (space separated list). Blank secret = reject (fail closed); 5 min tolerance."""
    import hashlib
    import hmac
    import time

    secret = settings.resend_webhook_secret
    mid, ts, sigs = headers.get("svix-id"), headers.get("svix-timestamp"), headers.get("svix-signature")
    if not (secret and mid and ts and sigs):
        return False
    try:
        if abs(time.time() - int(ts)) > 300:
            return False
        key = base64.b64decode(secret.split("_", 1)[1] if secret.startswith("whsec_") else secret)
    except Exception:
        return False
    expected = base64.b64encode(hmac.new(key, f"{mid}.{ts}.".encode() + raw, hashlib.sha256).digest()).decode()
    return any(ver == "v1" and hmac.compare_digest(sig, expected) for ver, _, sig in (p.partition(",") for p in sigs.split()))


# ── desktop modes: e-mail goes through the Medverse cloud gateway (S3d). No Resend key exists on a desktop. ───────

def not_configured_message() -> str:
    if settings.is_desktop:
        return "E-mail needs the Medverse cloud: the cloud address is not set or the licence is not active (see the Licence page)."
    return "Email is not configured on the server (RESEND_API_KEY / EMAIL_FROM_ADDRESS)."


def _gateway_configured() -> bool:
    from app.gateway.factory import get_client
    return get_client().configured()


def _send_via_gateway(msg: OutgoingEmail) -> str:
    """Same contract as send(): returns an id, raises EmailSkipped (nothing sent on purpose) or EmailError (transient flag drives the
    existing retry queue: no internet / provider busy = retry with backoff, quota / refused address = permanent)."""
    from app.gateway.client import GatewayError
    from app.gateway.factory import get_client

    to = normalize_email(msg.to)
    if not to:
        raise EmailError("Invalid recipient email address.", transient=False)
    payload: dict = {"to": to, "subject": msg.subject[:250], "html": msg.html, "text": msg.text}
    if msg.headers:
        payload["headers"] = msg.headers
    if msg.attachments:
        payload["attachments"] = [{"filename": a.filename, "content_base64": base64.b64encode(a.content).decode("ascii")} for a in msg.attachments]
    if msg.idempotency_key:
        payload["idempotency_key"] = msg.idempotency_key[:256]
    if settings.email_from_name:
        payload["from_name"] = settings.email_from_name
    if settings.email_reply_to and normalize_email(settings.email_reply_to):
        payload["reply_to"] = settings.email_reply_to
    try:
        out = get_client().send_email(payload)
    except GatewayError as e:
        if e.code in ("not_configured", "licence_unavailable"):
            raise EmailSkipped(e.code, e.message)
        logger.warning("gateway e-mail refused: %s", e.code)             # never the address, the body or the token
        raise EmailError(e.quota_text(), transient=e.transient, status=e.http or None)
    if out.get("status") == "skipped":
        raise EmailSkipped(str(out.get("reason") or "skipped"), str(out.get("message") or "Nothing was sent."))
    mid = str(out.get("id") or "")
    if not mid:
        raise EmailError("Email provider did not confirm the message.", transient=True)
    return mid
