"""Google OAuth, Gmail submission and account-wide quota for the hosted app."""

import base64
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text

from app.config import settings
from app.core.email_provider import EmailError, EmailSkipped, OutgoingEmail, normalize_email
from app.database import SessionLocal
from app.models.gmail import GmailConnection, GmailPolicy, GmailSubmission

SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
DAILY_LIMIT = 400


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    daily_limit: int | None = Field(None, ge=1, le=DAILY_LIMIT)
    monthly_limit: int | None = Field(None, ge=1, le=12400)
    manual: bool = True
    automatic: bool = True
    bulk: bool = True
    invoice: bool = True
    reminder: bool = True
    attachment_mb: int = Field(10, ge=1, le=10)


def policy_for(db, client_id):
    row = db.get(GmailPolicy, client_id)
    return Policy.model_validate(row.settings_json) if row else Policy()


def utcnow():
    return datetime.now(timezone.utc)


def utc(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def oauth_config(loopback_port=None):
    if settings.is_desktop:
        from app.core.gmail_desktop import WindowsProtector

        client_id = os.environ.get("GMAIL_DESKTOP_CLIENT_ID", "").strip()
        secret = os.environ.get("GMAIL_DESKTOP_CLIENT_SECRET", "").strip()
        if os.name != "nt" or not client_id or not secret:
            return None
        redirect = f"http://127.0.0.1:{loopback_port}/oauth/gmail" if loopback_port else ""
        return client_id, secret, redirect, WindowsProtector()
    client_id = os.environ.get("GMAIL_WEB_CLIENT_ID", "").strip()
    secret = os.environ.get("GMAIL_WEB_CLIENT_SECRET", "").strip()
    redirect = os.environ.get("GMAIL_WEB_REDIRECT_URI", "").strip()
    url = urllib.parse.urlsplit(redirect)
    if not all((client_id, secret, url.hostname)) or url.username or url.password or url.query or url.fragment:
        return None
    if url.scheme != "https" or url.path != "/api/email/gmail/callback":
        return None
    try:
        cipher = Fernet(os.environ.get("GMAIL_TOKEN_ENCRYPTION_KEY", "").encode())
    except ValueError:
        return None
    return client_id, secret, redirect, cipher


def _request(url, *, form=None, body=None, bearer=None, sending=False, empty=False):
    headers = {"Accept": "application/json"}
    data = None
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urllib.parse.urlencode(form).encode()
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return {} if empty else json.load(response)
    except urllib.error.HTTPError as exc:
        if sending and exc.code >= 500:
            raise EmailError("Gmail submission could not be confirmed. Check Gmail Sent before resending.") from None
        if exc.code == 429 or (sending and exc.code == 403):
            raise EmailError("Gmail quota or permission restriction. Check Gmail and try again later.", status=exc.code,
                             transient=exc.code == 429) from None
        raise EmailError("Google refused the request. Reconnect Gmail if access was revoked.", status=exc.code) from None
    except (OSError, ValueError):
        reason = ("Gmail submission could not be confirmed. Check Gmail Sent before resending." if sending else
                  "Google is temporarily unreachable or returned an invalid response.")
        raise EmailError(reason, transient=not sending) from None


def authorization_url(config, state, verifier):
    client_id, _, redirect, _ = config
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "state": state,
        "scope": f"openid email {SEND_SCOPE}", "access_type": "offline", "prompt": "select_account consent",
        "code_challenge": challenge, "code_challenge_method": "S256",
    })


def exchange(config, code, verifier):
    client_id, secret, redirect, _ = config
    tokens = _request(TOKEN_URL, form={"client_id": client_id, "client_secret": secret, "redirect_uri": redirect,
                                      "grant_type": "authorization_code", "code": code, "code_verifier": verifier})
    if not isinstance(tokens, dict) or not tokens.get("access_token") or not tokens.get("refresh_token") or SEND_SCOPE not in str(tokens.get("scope", "")).split():
        raise EmailError("Google did not grant offline Gmail sending access. Connect Gmail again.")
    profile = _request(USERINFO_URL, bearer=tokens["access_token"])
    address = normalize_email(profile.get("email")) if isinstance(profile, dict) and profile.get("email_verified") is True else None
    subject = profile.get("sub") if isinstance(profile, dict) else None
    if not address or not isinstance(subject, str) or not 0 < len(subject) <= 255:
        raise EmailError("Google did not return a verified email account.")
    return subject, address, tokens["refresh_token"]


def decrypt(config, encrypted):
    try:
        return config[3].decrypt(encrypted.encode()).decode()
    except (InvalidToken, OSError, ValueError):
        raise EmailError("Stored Gmail credentials could not be read. Reconnect Gmail.") from None


def usage(db, subject, now, *, cutoff=None):
    cutoff = cutoff or now - timedelta(days=1)
    query = db.query(GmailSubmission).filter(GmailSubmission.subject == subject,
        GmailSubmission.status.in_(("reserved", "submitted", "uncertain")), GmailSubmission.reserved_at > cutoff)
    return query.count(), query.with_entities(func.min(GmailSubmission.reserved_at)).scalar()


def daily_limit():
    return 100 if settings.is_desktop else DAILY_LIMIT


def _reserve(db, client_id, subject, request_id, policy):
    if db.bind.dialect.name != "postgresql":
        raise EmailSkipped("gmail_database", "Gmail sending requires PostgreSQL.")
    lock = int.from_bytes(hashlib.sha256(subject.encode()).digest()[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": lock})
    now = utcnow()
    prior = db.scalar(select(GmailSubmission).filter_by(client_id=client_id, request_id=request_id))
    if prior and prior.status != "rejected":
        if prior.status == "submitted":
            return prior.id, prior.provider_id
        raise EmailError("A previous Gmail submission could not be confirmed. Check Gmail Sent before resending.")
    count, _ = usage(db, subject, now)
    if count >= min(daily_limit(), policy.daily_limit or daily_limit()):
        raise EmailError("Medverse's rolling 24-hour Gmail allowance is full. Try again later.", transient=True, status=429)
    if policy.monthly_limit is not None:
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        monthly, _ = usage(db, subject, now, cutoff=month_start)
        if monthly >= policy.monthly_limit:
            raise EmailError("Medverse's monthly Gmail allowance is full.", status=429)
    row = prior or GmailSubmission(client_id=client_id, request_id=request_id)
    row.subject, row.reserved_at, row.status = subject, now, "reserved"
    db.add(row)
    db.flush()
    row_id = row.id
    db.commit()
    return row_id, None


def message_bytes(address: str, msg: OutgoingEmail, attachment_mb=10) -> bytes:
    recipient = normalize_email(msg.to)
    if not recipient:
        raise EmailError("Invalid recipient email address.")
    if sum(len(a.content) for a in msg.attachments) > attachment_mb * 1024 * 1024:
        raise EmailError(f"Attachments exceed the {attachment_mb} MB Medverse Gmail limit.")
    message = EmailMessage()
    message["From"], message["To"] = address, recipient
    message["Subject"] = " ".join(msg.subject.splitlines())[:250]
    for header in ("List-Unsubscribe", "List-Unsubscribe-Post"):
        if value := msg.headers.get(header):
            message[header] = value
    message.set_content(msg.text)
    if msg.html:
        message.add_alternative(msg.html, subtype="html")
    for attachment in msg.attachments:
        filename = " ".join(attachment.filename.splitlines())[:200]
        message.add_attachment(attachment.content, maintype="application", subtype="pdf", filename=filename)
    return message.as_bytes()


def selected(db, client_id: int) -> bool:
    return db.get(GmailConnection, client_id) is not None


def unresolved_submission(db, client_id, request_id) -> bool:
    return bool(request_id and db.query(GmailSubmission).filter_by(client_id=client_id, request_id=request_id)
                .filter(GmailSubmission.status.in_(("reserved", "uncertain", "submitted"))).first())


def send_for_tenant(client_id: int, msg: OutgoingEmail, session_factory=SessionLocal, *, category="test", source="manual"):
    from app.core import email_provider

    with session_factory() as db:
        use_gmail = selected(db, client_id)
    return send(client_id, msg, category=category, source=source) if use_gmail else email_provider.send(msg)


def send(client_id: int, msg: OutgoingEmail, *, category="test", source="manual"):
    config = oauth_config()
    if not config or not settings.email_enabled or settings.email_dry_run:
        raise EmailSkipped("gmail_off", "Gmail sending is disabled on this server.")
    to = normalize_email(msg.to)
    gmail_test_recipients = {
        address.strip().lower() for address in os.environ.get("GMAIL_TEST_RECIPIENTS", "").split(",") if address.strip()
    }
    if (gmail_test_recipients or settings.env != "production") and to not in gmail_test_recipients:
        raise EmailSkipped("sandbox", "Gmail test mode allows only GMAIL_TEST_RECIPIENTS addresses.")
    if not msg.idempotency_key:
        raise EmailError("A submission ID is required to send Gmail.")
    with SessionLocal() as db:
        policy = policy_for(db, client_id)
        if (not policy.enabled or not getattr(policy, source) or (source == "bulk" and not policy.manual)
                or (category != "test" and not getattr(policy, category))):
            raise EmailSkipped("gmail_policy", "This type of Gmail sending is disabled by the administrator.")
        account = db.get(GmailConnection, client_id)
        if not account or not account.refresh_ciphertext:
            raise EmailSkipped("gmail_disconnected", "Connect Gmail again before sending.")
        subject, address, encrypted = account.subject, account.address, account.refresh_ciphertext
    raw = message_bytes(address, msg, policy.attachment_mb)
    try:
        refreshed = _request(TOKEN_URL, form={"client_id": config[0], "client_secret": config[1], "grant_type": "refresh_token",
                                             "refresh_token": decrypt(config, encrypted)})
    except EmailError as exc:
        if exc.status in (400, 401):
            with SessionLocal() as db:
                db.query(GmailConnection).filter_by(client_id=client_id, refresh_ciphertext=encrypted).update({"refresh_ciphertext": None})
                db.commit()
        raise
    access_token = refreshed.get("access_token") if isinstance(refreshed, dict) else None
    if not access_token:
        raise EmailError("Google did not return a Gmail access token.", transient=True)
    with SessionLocal() as db:
        row_id, sent_id = _reserve(db, client_id, subject, msg.idempotency_key, policy)
    if sent_id:
        return sent_id
    status, provider_id = "uncertain", None
    try:
        result = _request(SEND_URL, bearer=access_token, body={"raw": base64.urlsafe_b64encode(raw).decode()}, sending=True)
        provider_id = result.get("id") if isinstance(result, dict) else None
        if not provider_id:
            raise EmailError("Gmail submission could not be confirmed. Check Gmail Sent before resending.")
        status = "submitted"
        return provider_id
    except EmailError as exc:
        if exc.status is not None and 400 <= exc.status < 500:
            status = "rejected"
        raise
    finally:
        with SessionLocal() as db:
            row = db.get(GmailSubmission, row_id)
            row.status, row.provider_id = status, provider_id
            db.commit()
