"""E-mail through Resend. The caller chooses recipient, subject and content; the gateway owns the sender address and the key.

A message is "accepted" ONLY when Resend answers 2xx with an id (accepted is not delivered). Resend's own error text is never forwarded.
Safe mode (as in the cloud product): when GATEWAY_EMAIL_TEST_RECIPIENTS is set, or GATEWAY_ENV is not prod, only those addresses are mailed.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass

from .. import errors as E
from ..config import Settings
from .base import HttpFn, NetworkError

RESEND_URL = "https://api.resend.com/emails"
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
ALLOWED_HEADERS = {"list-unsubscribe": "List-Unsubscribe", "list-unsubscribe-post": "List-Unsubscribe-Post"}
MAX_HTML = 1_000_000
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS = 5


def normalize_email(raw: str | None) -> str | None:
    v = (raw or "").strip().lower()
    if not v or len(v) > 254 or any(c in v for c in "\r\n\t ,;<>"):
        return None
    return v if _EMAIL_RE.match(v) else None


@dataclass
class EmailRequest:
    to: str
    subject: str
    html: str
    text: str
    attachments: list[tuple[str, str]]       # (filename, base64 content)
    headers: dict[str, str]
    idempotency_key: str | None
    from_name: str | None
    reply_to: str | None


def validate(req: dict) -> EmailRequest:
    to = normalize_email(req.get("to"))
    if not to:
        raise E.InvalidRequest("Invalid recipient email address.", details={"fields": ["to"]})
    subject = str(req.get("subject") or "").replace("\r", " ").replace("\n", " ").strip()
    if not subject:
        raise E.InvalidRequest("The subject is empty.", details={"fields": ["subject"]})
    html, text = str(req.get("html") or ""), str(req.get("text") or "")
    if len(html) > MAX_HTML or len(text) > MAX_HTML:
        raise E.PayloadTooLarge("The message body is too large.")
    if not html and not text:
        raise E.InvalidRequest("The message has no body.", details={"fields": ["html", "text"]})
    atts, total = [], 0
    for a in req.get("attachments") or []:
        name = re.sub(r"[^A-Za-z0-9._ -]", "_", str((a or {}).get("filename") or ""))[:120].strip()
        content = str((a or {}).get("content_base64") or "")
        if not name or not content:
            raise E.InvalidRequest("An attachment needs a filename and content.", details={"fields": ["attachments"]})
        try:
            total += len(base64.b64decode(content, validate=True))
        except (binascii.Error, ValueError):
            raise E.InvalidRequest("An attachment is not valid base64.", details={"fields": ["attachments"]}) from None
        atts.append((name, content))
    if len(atts) > MAX_ATTACHMENTS or total > MAX_ATTACHMENT_BYTES:
        raise E.PayloadTooLarge("Attachments are too large (max 5 files, 10 MB together).")
    headers: dict[str, str] = {}
    for k, v in (req.get("headers") or {}).items():
        canon = ALLOWED_HEADERS.get(str(k).strip().lower())
        sv = str(v)
        if canon is None or "\r" in sv or "\n" in sv or len(sv) > 1000:
            raise E.InvalidRequest("A message header is not allowed.", details={"fields": ["headers"]})
        headers[canon] = sv
    reply_to = None
    if req.get("reply_to"):
        reply_to = normalize_email(req.get("reply_to"))
        if not reply_to:
            raise E.InvalidRequest("Invalid reply-to address.", details={"fields": ["reply_to"]})
    name = re.sub(r'[\r\n"<>]', "", str(req.get("from_name") or "")).strip()[:60] or None
    key = str(req.get("idempotency_key") or "")[:256] or None
    return EmailRequest(to, subject[:250], html, text, atts, headers, key, name, reply_to)


class ResendMailer:
    def __init__(self, settings: Settings, http: HttpFn):
        self.s, self.http = settings, http

    def configured(self) -> bool:
        return bool(self.s.resend_api_key and normalize_email(self.s.email_from_address))

    def mode(self) -> str:
        if not self.s.email_enabled:
            return "off"
        if self.s.email_dry_run:
            return "dry_run"
        if self.s.email_test_recipients or self.s.env != "prod":
            return "sandbox"
        return "live"

    def send(self, req: EmailRequest) -> dict:
        """{"status": "sent", "id": ...} or {"status": "skipped", "reason": ...}. Raises ApiError for provider problems."""
        m = self.mode()
        if m == "off":
            return {"status": "skipped", "reason": "email_off", "message": "E-mail is switched off at the Medverse cloud."}
        if m == "dry_run":
            return {"status": "skipped", "reason": "dry_run", "message": "Dry run: nothing was sent."}
        if not self.configured():
            raise E.VendorNotConfigured()
        if m == "sandbox" and req.to not in self.s.email_test_recipients:
            return {"status": "skipped", "reason": "sandbox", "message": "Test mode: this address is not on the test list, so nothing was sent."}
        sender_name = req.from_name or re.sub(r'[\r\n"<>]', "", self.s.email_from_name).strip()
        sender = f"{sender_name} <{self.s.email_from_address}>" if sender_name else self.s.email_from_address
        payload: dict = {"from": sender, "to": [req.to], "subject": req.subject, "html": req.html, "text": req.text}
        if req.reply_to:
            payload["reply_to"] = req.reply_to
        if req.headers:
            payload["headers"] = req.headers
        if req.attachments:
            payload["attachments"] = [{"filename": n, "content": c} for n, c in req.attachments]
        headers = {"Authorization": f"Bearer {self.s.resend_api_key}", "Content-Type": "application/json", "User-Agent": "medverse-gateway/1.0"}
        if req.idempotency_key:
            headers["Idempotency-Key"] = req.idempotency_key
        try:
            res = self.http("POST", RESEND_URL, headers, json.dumps(payload).encode("utf-8"), self.s.email_timeout_seconds)
        except NetworkError:
            raise E.VendorUnavailable("The e-mail provider could not be reached.") from None
        if res.status == 429 or res.status >= 500:
            raise E.VendorBusy("The e-mail provider is busy. It will be retried.", details={"http": res.status})
        if res.status in (401, 403):
            raise E.VendorNotConfigured(details={"http": res.status})
        if not 200 <= res.status < 300:
            raise E.VendorRejected("The e-mail provider refused this message (check the address).", details={"http": res.status})
        try:
            mid = str(json.loads(res.body.decode("utf-8")).get("id") or "")
        except (ValueError, AttributeError):
            mid = ""
        if not mid:
            raise E.VendorUnavailable("The e-mail provider did not confirm the message.")
        return {"status": "sent", "id": mid}
