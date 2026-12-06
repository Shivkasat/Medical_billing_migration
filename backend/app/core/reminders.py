"""
Payment reminders engine: customer list, campaigns, dispatch, automation rules, provider events.

Where the numbers come from: core/outstanding.py, recomputed EVERY time (list, preview, and again right before each message
is sent), so a customer who paid in full after a campaign was created / scheduled is skipped with reason "paid_in_full".
That recheck is also the "cancel pending reminders after payment" rule - nothing needs to be deleted when a payment is posted.

Queue = the database (reminder_recipients rows), no Redis / Celery needed. `python -m app.worker` calls tick() every ~30 s:
  1. scheduled campaigns whose time has come -> queued (an "all customers" campaign gets its recipients NOW, so a customer who
     became outstanding after it was scheduled is included, and one who paid is not),
  2. automation rules are evaluated once per shop-local day (after the send time, outside quiet hours, on active days),
  3. a small batch of pending recipients per shop is claimed (status processing, committed), then sent WITHOUT an open
     database transaction. Postgres: FOR UPDATE SKIP LOCKED, so two workers never take the same row.
A crash after the claim only leaves rows "processing"; they are put back to pending after STALE_MINUTES, and the provider
idempotency key (one per recipient + send_round) makes the repeat send harmless. Transient errors retry with exponential
backoff (1, 2, 4 ... min, max 1 h) up to EMAIL_MAX_ATTEMPTS, then the row is "failed" (visible, retryable by hand).
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import email_provider as ep
from app.core import gmail
from app.core import email_render as er
from app.core import whatsapp as wa
from app.core.outstanding import CustomerOutstanding, outstanding_by_phone
from app.core.shop import get_shop_info, get_setting
from app.core.tenancy import TenantScope
from app.core.whatsapp_invoice import normalize_phone
from app.models.business import Sale, SaleItem, SalePayment
from app.models.notifications import (
    CustomerContact, NotificationLog, ReminderCampaign, ReminderRecipient, ReminderRule, ReminderSettings,
)
from app.models.platform import Client
from app.models.whatsapp import WhatsAppConnection, WhatsAppMessage

logger = logging.getLogger("billing.reminders")

STALE_MINUTES = 10
BATCH_PER_TENANT = 5
MAX_PHONES = 5000
ACTIVE_CAMPAIGN = ("queued", "processing")
SENT_OK = ("sent", "delivered")
RECENT_GUARD_HOURS = 24


class CampaignError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# ── settings / time ───────────────────────────────────────────────────────────────────────────
def get_settings(t: TenantScope) -> ReminderSettings:
    """The shop's settings row (created with defaults on first use; the caller commits)."""
    rs = t.query(ReminderSettings).first()
    if rs is None:
        rs = t.create(ReminderSettings)
        rs.automation_on, rs.channel_email, rs.channel_whatsapp = False, True, False
        rs.credit_days, rs.language, rs.attach_invoices = 0, "en", False
        rs.timezone, rs.send_time, rs.active_days = "Asia/Kolkata", "10:00", "0,1,2,3,4,5,6"
        rs.max_reminders, rs.min_gap_days, rs.daily_limit = 3, 7, 100
        rs.quiet_start, rs.quiet_end, rs.require_approval = "21:00", "09:00", False
        t.db.flush()
    return rs


def tz_of(rs: ReminderSettings):
    try:
        return ZoneInfo(rs.timezone or "Asia/Kolkata")
    except Exception:
        return timezone.utc


def parse_hhmm(v: str, default: str) -> dtime:
    try:
        h, m = (v or default).split(":")
        return dtime(int(h), int(m))
    except Exception:
        h, m = default.split(":")
        return dtime(int(h), int(m))


def in_quiet_hours(rs: ReminderSettings, now: datetime) -> bool:
    start, end = parse_hhmm(rs.quiet_start, "21:00"), parse_hhmm(rs.quiet_end, "09:00")
    if start == end:
        return False
    cur = now.astimezone(tz_of(rs)).time()
    return (start <= cur or cur < end) if start > end else (start <= cur < end)


def quiet_end_utc(rs: ReminderSettings, now: datetime) -> datetime:
    tz = tz_of(rs)
    local = now.astimezone(tz)
    end = parse_hhmm(rs.quiet_end, "09:00")
    cand = datetime.combine(local.date(), end, tzinfo=tz)
    if cand <= local:
        cand += timedelta(days=1)
    return cand.astimezone(timezone.utc)


def shop_for_email(t: TenantScope) -> dict:
    shop = get_shop_info(t)
    shop["logo_url"] = get_setting(t, "shopLogoUrl", "") or ""
    from app.core.invoice_templates import get_invoice_config
    shop["invoice_config"] = get_invoice_config(t)
    return shop


def saved_templates(rs: ReminderSettings) -> dict:
    return {"subject": rs.subject_tpl, "greeting": rs.greeting_tpl, "body": rs.body_tpl, "signature": rs.signature_tpl}


def campaign_options(c: ReminderCampaign) -> dict:
    try:
        d = json.loads(c.template_json or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


# ── customer list ─────────────────────────────────────────────────────────────────────────────
def find_customers(t: TenantScope, rs: ReminderSettings, now: datetime, phones: set[str] | None = None) -> dict[str, CustomerOutstanding]:
    tz = tz_of(rs)
    return outstanding_by_phone(t, now.astimezone(tz).date(), tz, rs.credit_days, phones)


def contacts_map(t: TenantScope, phones) -> dict[str, CustomerContact]:
    phones = list(phones)
    if not phones:
        return {}
    out = {}
    for i in range(0, len(phones), 500):
        for c in t.query(CustomerContact).filter(CustomerContact.phone.in_(phones[i:i + 500])).all():
            out[c.phone] = c
    return out


def reminder_stats(t: TenantScope, phones) -> dict[str, tuple[int, datetime | None]]:
    """phone -> (reminders sent, last sent at); only messages the provider accepted count."""
    phones = list(phones)
    out: dict[str, tuple[int, datetime | None]] = {}
    for i in range(0, len(phones), 500):
        rows = (t.db.query(NotificationLog.customer_phone, func.count(NotificationLog.id), func.max(NotificationLog.sent_at))
                .filter(NotificationLog.client_id == t.client_id, NotificationLog.kind == "reminder",
                        NotificationLog.status.in_(SENT_OK + ("bounced", "complained")),
                        NotificationLog.customer_phone.in_(phones[i:i + 500]))
                .group_by(NotificationLog.customer_phone).all())
        for p, n, last in rows:
            out[p] = (int(n), _aware(last))
    return out


def next_scheduled(t: TenantScope, phones) -> dict[str, datetime | None]:
    phones = list(phones)
    out: dict[str, datetime | None] = {}
    for i in range(0, len(phones), 500):
        rows = (t.db.query(ReminderRecipient.customer_phone, func.min(ReminderCampaign.scheduled_at))
                .join(ReminderCampaign, ReminderCampaign.id == ReminderRecipient.campaign_id)
                .filter(ReminderRecipient.client_id == t.client_id, ReminderRecipient.status == "pending",
                        ReminderCampaign.status.in_(("scheduled", "queued", "awaiting_approval")),
                        ReminderRecipient.customer_phone.in_(phones[i:i + 500]))
                .group_by(ReminderRecipient.customer_phone).all())
        for p, when in rows:
            out[p] = _aware(when)
    return out


def customer_rows(t: TenantScope, rs: ReminderSettings, now: datetime, f: dict) -> list[dict]:
    cust = find_customers(t, rs, now)
    contacts = contacts_map(t, cust.keys())
    stats = reminder_stats(t, cust.keys())
    nxt = next_scheduled(t, cust.keys())
    q = (f.get("q") or "").strip().lower()
    rows = []
    for phone, c in cust.items():
        ct = contacts.get(phone)
        email = ep.normalize_email(ct.email) if ct and ct.email else None
        n_sent, last = stats.get(phone, (0, None))
        total, overdue = c.total, c.max_days_overdue
        if q and not any(q in hay for hay in (c.name.lower(), phone.lower(), (ct.email or "").lower() if ct else "")):
            continue
            continue
        if f.get("min_balance") is not None and total < f["min_balance"]: continue
        if f.get("max_balance") is not None and total > f["max_balance"]: continue
        if f.get("min_overdue") is not None and overdue < f["min_overdue"]: continue
        if f.get("max_overdue") is not None and overdue > f["max_overdue"]: continue
        if f.get("invoice_from") and not any(i.invoice_date >= f["invoice_from"] for i in c.invoices): continue
        if f.get("invoice_to") and not any(i.invoice_date <= f["invoice_to"] for i in c.invoices): continue
        if f.get("has_email") is True and not email: continue
        if f.get("has_email") is False and email: continue
        rem = f.get("reminded")
        if rem == "never" and n_sent: continue
        if rem == "recent" and not (last and last >= now - timedelta(days=7)): continue
        if rem == "ever" and not n_sent: continue
        opted = bool(ct and ct.email_opt_out)
        status = ("opted_out" if opted else "scheduled" if nxt.get(phone) else "no_email" if not email else "reminded" if n_sent else "never_reminded")
        rows.append({
            "phone": phone, "name": c.name, "email": ct.email if ct else None, "email_valid": bool(email), "email_opt_out": opted,
            "total": total, "invoice_count": len(c.invoices), "oldest_invoice_date": c.oldest_date.isoformat(),
            "days_overdue": overdue, "last_reminder_at": last.isoformat() if last else None, "reminder_count": n_sent,
            "next_reminder_at": nxt[phone].isoformat() if nxt.get(phone) else None, "status": status,
        })
    key = f.get("sort") or "total"
    rows.sort(key=lambda r: (r["name"].lower() if key == "name" else -(r["days_overdue"] if key == "overdue" else r["total"])))
    return rows


def estimate(t: TenantScope, rs: ReminderSettings, now: datetime, phones: set[str] | None) -> dict:
    cust = find_customers(t, rs, now, phones)
    contacts = contacts_map(t, cust.keys())
    with_email = sum(1 for p in cust if contacts.get(p) and ep.normalize_email(contacts[p].email) and not contacts[p].email_opt_out)
    opted = sum(1 for p in cust if contacts.get(p) and contacts[p].email_opt_out)
    wa_ok = sum(1 for p in cust if normalize_phone(p))
    return {
        "customers": len(cust), "total_outstanding": round(sum(c.total for c in cust.values()), 2),
        "with_email": with_email, "missing_email": len(cust) - with_email - opted, "opted_out": opted, "whatsapp_possible": wa_ok,
        "requires_confirmation": len(cust) > settings.email_bulk_confirm_threshold,
        "confirm_threshold": settings.email_bulk_confirm_threshold,
    }


# ── campaigns ────────────────────────────────────────────────────────────────────────────────
def _channels(c: ReminderCampaign) -> list[str]:
    return (["email"] if c.channel_email else []) + (["whatsapp"] if c.channel_whatsapp else [])


def _recently_reminded(t: TenantScope, phones, now: datetime) -> set[str]:
    since = now - timedelta(hours=RECENT_GUARD_HOURS)
    phones = list(phones)
    out: set[str] = set()
    for i in range(0, len(phones), 500):
        rows = (t.db.query(NotificationLog.customer_phone)
                .filter(NotificationLog.client_id == t.client_id, NotificationLog.kind == "reminder",
                        NotificationLog.status.in_(SENT_OK), NotificationLog.sent_at >= since,
                        NotificationLog.customer_phone.in_(phones[i:i + 500])).distinct().all())
        out |= {r[0] for r in rows}
    return out


def _add_recipients(t: TenantScope, c: ReminderCampaign, rs: ReminderSettings, now: datetime, wanted: dict[str, str | None]) -> int:
    """wanted = {phone: name or None}. Creates one row per customer x channel; pending rows are re-checked again at send time."""
    cust = find_customers(t, rs, now, set(wanted))
    recent = _recently_reminded(t, wanted, now) if c.kind == "manual" and not campaign_options(c).get("force") else set()
    n = 0
    for phone, name in wanted.items():
        o = cust.get(phone)
        for ch in _channels(c):
            reason = "paid_in_full" if o is None else "reminded_recently" if phone in recent else None
            t.create(ReminderRecipient, campaign_id=c.id, customer_phone=phone, customer_name=(o.name if o else name) or phone,
                     channel=ch, status="skipped" if reason else "pending", skip_reason=reason,
                     amount_snapshot=o.total if o else 0.0, attempts=0, send_round=0)
            n += 1
    t.db.flush()
    return n


def materialize_all(t: TenantScope, c: ReminderCampaign, rs: ReminderSettings, now: datetime) -> int:
    if c.audience != "all" or t.query(ReminderRecipient).filter_by(campaign_id=c.id).first():
        return 0
    cust = find_customers(t, rs, now)
    return _add_recipients(t, c, rs, now, {p: o.name for p, o in cust.items()})


def create_campaign(t: TenantScope, rs: ReminderSettings, now: datetime, *, user_id: int | None, name: str, audience: str,
                    phones: list[str], email: bool, whatsapp: bool, schedule_at: datetime | None, as_draft: bool,
                    templates: dict, attach_invoices: bool, key: str, force: bool, confirm_large: bool,
                    kind: str = "manual", rule_id: int | None = None, status_override: str | None = None):
    """Returns (campaign, created). A repeated key returns the first campaign untouched (no second send)."""
    existing = t.query(ReminderCampaign).filter_by(idempotency_key=key).first()
    if existing:
        return existing, False
    if not (email or whatsapp):
        raise CampaignError("Choose at least one channel (Email or WhatsApp).")
    if audience not in ("all", "selected"):
        raise CampaignError("Audience must be 'all' or 'selected'.")
    if audience == "selected":
        phones = list(dict.fromkeys(str(p).strip() for p in phones if str(p).strip()))
        if not phones:
            raise CampaignError("Select at least one customer.")
        if len(phones) > MAX_PHONES:
            raise CampaignError(f"Too many customers selected (max {MAX_PHONES}).")
    if schedule_at is not None:
        schedule_at = _aware(schedule_at)
        if schedule_at < now + timedelta(minutes=1):
            raise CampaignError("Schedule time must be in the future.")
        if schedule_at > now + timedelta(days=365):
            raise CampaignError("Schedule time is too far ahead (max 1 year).")
    if not as_draft and kind == "manual" and schedule_at is None:
        n = len(find_customers(t, rs, now, set(phones) if audience == "selected" else None))
        if n == 0:
            raise CampaignError("No customer with an outstanding balance in this selection.")
        if n > settings.email_bulk_confirm_threshold and not confirm_large:
            raise CampaignError(f"This will message {n} customers. Please confirm the large send.", 409)
    status = status_override or ("draft" if as_draft else "scheduled" if schedule_at else "queued")
    c = t.create(ReminderCampaign, name=(name or "Payment reminders").strip()[:120], kind=kind, audience=audience, status=status,
                 channel_email=bool(email), channel_whatsapp=bool(whatsapp), scheduled_at=schedule_at, rule_id=rule_id,
                 idempotency_key=key[:120], attach_invoices=bool(attach_invoices), created_by=user_id,
                 template_json=json.dumps({"t": templates, "force": bool(force)}))
    t.db.flush()
    if audience == "selected":
        cust_names = {p: None for p in phones}
        _add_recipients(t, c, rs, now, cust_names)
    elif status == "queued":
        materialize_all(t, c, rs, now)
    return c, True


def campaign_counts(t: TenantScope, campaign_id: int) -> dict:
    rows = (t.db.query(ReminderRecipient.status, func.count(ReminderRecipient.id))
            .filter(ReminderRecipient.client_id == t.client_id, ReminderRecipient.campaign_id == campaign_id)
            .group_by(ReminderRecipient.status).all())
    d = {s: int(n) for s, n in rows}
    d["total"] = sum(d.values())
    d["queued"] = d.get("pending", 0)
    return d


def cancel_campaign(t: TenantScope, c: ReminderCampaign) -> None:
    if c.status in ("completed", "cancelled"):
        raise CampaignError(f"This campaign is already {c.status}.", 409)
    c.status = "cancelled"
    c.completed_at = utcnow()
    for r in t.query(ReminderRecipient).filter_by(campaign_id=c.id, status="pending").all():
        r.status, r.skip_reason = "skipped", "cancelled"


def retry_recipient(t: TenantScope, r: ReminderRecipient) -> None:
    if r.status != "failed":
        raise CampaignError("Only failed messages can be retried.", 409)
    c = t.query(ReminderCampaign).filter_by(id=r.campaign_id).first()
    if c is None or c.status == "cancelled":
        raise CampaignError("This campaign was cancelled.", 409)
    log = t.query(NotificationLog).filter_by(id=r.log_id).first() if r.log_id else None
    if log and gmail.unresolved_submission(t.db, t.client_id, log.idempotency_key):
        raise CampaignError("A prior Gmail attempt may have been submitted. Check Gmail Sent before sending another message.", 409)
    r.status, r.attempts, r.send_round, r.next_attempt_at, r.error, r.skip_reason = "pending", 0, (r.send_round or 0) + 1, None, None, None
    if c.status in ("completed", "processing"):
        c.status, c.completed_at = "queued", None


# ── sending one recipient ────────────────────────────────────────────────────────────────────
@dataclass
class _Plan:
    outcome: str                      # send_email | send_whatsapp | skip | wait
    reason: str | None = None
    wait_until: datetime | None = None
    to: str | None = None
    subject: str | None = None
    html: str | None = None
    text: str | None = None
    attachments: list | None = None
    headers: dict | None = None
    name: str | None = None
    log_id: int | None = None
    key: str | None = None
    client_id: int = 0
    campaign_id: int = 0
    attempts: int = 0
    total: float = 0.0
    email_source: str = "bulk"


def _attachments(t: TenantScope, cust: CustomerOutstanding, shop: dict) -> list[ep.Attachment]:
    out: list[ep.Attachment] = []
    size = 0
    for inv in sorted(cust.invoices, key=lambda i: i.invoice_date)[:5]:
        sale = t.query(Sale).filter_by(id=inv.sale_id).first()
        if not sale:
            continue
        pdf = er.build_invoice_pdf(shop, sale, list(sale.items), inv.paid)
        size += len(pdf)
        if size > 8 * 1024 * 1024:
            break
        out.append(ep.Attachment(f"{sale.invoice_no}.pdf", pdf))
    return out


def _plan(db: Session, rid: int, now: datetime) -> _Plan | None:
    r = db.get(ReminderRecipient, rid)
    if r is None:
        return None
    c = db.get(ReminderCampaign, r.campaign_id)
    p = _Plan("skip", client_id=r.client_id, campaign_id=r.campaign_id)

    def skip(reason):
        p.outcome, p.reason = "skip", reason
        return p

    if c is None or c.status in ("cancelled", "draft", "completed"):
        return skip("cancelled")
    t = TenantScope(db, r.client_id)
    client = db.get(Client, r.client_id)
    if client is None or client.status == "suspended" or client.is_expired:
        return skip("shop_inactive")
    rs = get_settings(t)
    cust = find_customers(t, rs, now, {r.customer_phone}).get(r.customer_phone)
    if cust is None:
        return skip("paid_in_full")                       # revalidated right before sending
    ct = t.query(CustomerContact).filter_by(phone=r.customer_phone).first()
    if ct and ct.email_opt_out:
        return skip("opted_out")
    if c.kind == "automation":
        p.email_source = "automatic"
        if in_quiet_hours(rs, now):
            p.outcome, p.wait_until = "wait", quiet_end_utc(rs, now)
            return p
        tz = tz_of(rs)
        midnight = datetime.combine(now.astimezone(tz).date(), dtime(0, 0), tzinfo=tz).astimezone(timezone.utc)
        today_n = (t.db.query(func.count(NotificationLog.id))
                   .filter(NotificationLog.client_id == r.client_id, NotificationLog.kind == "reminder",
                           NotificationLog.created_at >= midnight, NotificationLog.status != "skipped").scalar() or 0)
        if today_n >= rs.daily_limit:
            p.outcome, p.wait_until = "wait", midnight + timedelta(days=1, minutes=1)
            return p
    shop = shop_for_email(t)
    opts = campaign_options(c)
    tpl = er.effective_templates(rs.language, saved_templates(rs), opts.get("t"))
    p.name, p.total, p.attempts = cust.name, cust.total, r.attempts or 0
    p.key = f"camp:{c.id}:{r.customer_phone}:{r.channel}:{r.send_round or 0}"
    if r.channel == "email":
        to = ep.normalize_email(ct.email if ct else None)
        if not to:
            return skip("no_valid_email")
        unsub = None
        headers = {}
        if settings.public_base_url:
            unsub = f"{settings.public_base_url}/api/email/unsubscribe?token={er.make_unsub_token(r.client_id, r.customer_phone)}"
            headers = {"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
        subject, html, text = er.render_reminder(shop, cust, tpl, rs.language, unsub)
        p.outcome, p.to, p.subject, p.html, p.text, p.headers = "send_email", to, subject, html, text, headers
        if c.attach_invoices:
            p.attachments = _attachments(t, cust, shop)
    else:
        subject, _html, text = er.render_reminder(shop, cust, tpl, rs.language, None)
        p.outcome, p.to, p.subject, p.text = "send_whatsapp", r.customer_phone, subject, text
    return p


def _whatsapp_send(db: Session, client_id: int, phone: str, text: str) -> tuple[str, str | None, str | None]:
    """(status, reason, message_id). Same Meta rules as core/whatsapp_invoice.py (24 h window, daily limit); that module is untouched."""
    t = TenantScope(db, client_id)
    conn = t.query(WhatsAppConnection).first()
    token = wa.decrypt_token(conn.access_token_enc) if conn else None
    if conn is None or (not token and not wa.settings.whatsapp_dry_run):
        return "skipped", "whatsapp_not_connected", None
    to = normalize_phone(phone)
    if not to:
        return "skipped", "no_valid_phone", None
    now = utcnow()
    open_window = (t.query(WhatsAppMessage).filter(WhatsAppMessage.direction == "in", WhatsAppMessage.customer_wa_id == to,
                   WhatsAppMessage.created_at >= now - timedelta(hours=24)).first()) is not None
    if not open_window:
        return "skipped", "whatsapp_window_closed", None
    sent_24h = t.query(WhatsAppMessage).filter(WhatsAppMessage.direction == "out", WhatsAppMessage.created_at >= now - timedelta(hours=24)).count()
    if sent_24h >= (conn.daily_reply_limit or 0):
        return "skipped", "whatsapp_daily_limit", None
    try:
        out_id = wa.send_text(token or "", conn.phone_number_id, to, text[:3500])
    except wa.WhatsAppError as e:
        return "failed", str(e)[:250], None
    t.create(WhatsAppMessage, wa_message_id=f"out:{out_id}", direction="out", customer_wa_id=to, body="[Reminder]", outcome="reminder")
    db.commit()
    return "sent", None, out_id


def _whatsapp_send_desktop(db: Session, client_id: int, phone: str, name: str | None, total) -> tuple[str, str | None, str | None]:
    """Desktop: the reminder is a pre-approved TEMPLATE sent through the Medverse cloud (a free-form text is not allowed outside the 24 h
    window and the inbound webhook that would open it does not exist on a desktop). Params: shop name, customer name, amount due."""
    from app.core.whatsapp_invoice import _money
    t = TenantScope(db, client_id)
    to = normalize_phone(phone)
    if not to:
        return "skipped", "no_valid_phone", None
    client = db.get(Client, client_id)
    try:
        out_id = wa.send_via_gateway(to, template="reminder", params=[(client.shop_name if client else "") or "Your pharmacy", name or "Customer", _money(total or 0)])
    except wa.WhatsAppError as e:
        return "failed", str(e)[:250], None
    t.create(WhatsAppMessage, wa_message_id=f"out:{out_id}", direction="out", customer_wa_id=to, body="[Reminder]", outcome="reminder")
    db.commit()
    return "sent", None, out_id


def _process_one(rid: int, session_factory, now: datetime, sleep) -> None:
    with session_factory() as db:
        plan = _plan(db, rid, now)
        if plan is None:
            return
        r = db.get(ReminderRecipient, rid)
        if plan.outcome in ("skip", "wait"):
            if plan.outcome == "skip":
                r.status, r.skip_reason = "skipped", plan.reason
            else:
                r.status, r.next_attempt_at, r.locked_at = "pending", plan.wait_until, None
            db.commit()
            return
        ch = "email" if plan.outcome == "send_email" else "whatsapp"
        t = TenantScope(db, plan.client_id)
        log = t.query(NotificationLog).filter_by(idempotency_key=plan.key).first()
        if log is None:
            log = t.create(NotificationLog, channel=ch, kind="reminder", campaign_id=plan.campaign_id, customer_phone=r.customer_phone,
                           customer_name=plan.name, to_address=plan.to, subject=(plan.subject or "")[:250], status="sending",
                           attempts=0, idempotency_key=plan.key)
        log.status, log.attempts = "sending", (log.attempts or 0) + 1
        db.flush()
        log_id, attempts, client_id, phone = log.id, log.attempts, plan.client_id, r.customer_phone
        r.log_id, r.attempts = log_id, attempts
        db.commit()                                                      # claim is durable; NO transaction is open during the send below

    status, reason, mid, transient = "failed", None, None, False
    if plan.outcome == "send_email":
        try:
            mid = gmail.send_for_tenant(client_id, ep.OutgoingEmail(to=plan.to, subject=plan.subject, html=plan.html, text=plan.text,
                                           attachments=plan.attachments or [], headers=plan.headers or {}, idempotency_key=plan.key),
                                        session_factory, category="reminder", source=plan.email_source)
            status = "sent"
        except ep.EmailSkipped as e:
            status, reason = "skipped", e.reason
        except ep.EmailError as e:
            status, reason, transient = "failed", e.message, e.transient
        sleep(settings.email_send_interval_seconds)                      # Resend rate limit
    else:
        with session_factory() as wdb:
            if settings.is_desktop:
                status, reason, mid = _whatsapp_send_desktop(wdb, client_id, phone, plan.name, plan.total)
            else:
                status, reason, mid = _whatsapp_send(wdb, client_id, phone, plan.text)

    with session_factory() as db:
        log, r = db.get(NotificationLog, log_id), db.get(ReminderRecipient, rid)
        retry = status == "failed" and transient and attempts < settings.email_max_attempts
        log.provider_message_id = mid or log.provider_message_id
        log.error = (reason or "")[:300] or None
        if status == "sent":
            log.status, log.sent_at = "sent", now
            r.status, r.error, r.skip_reason = "sent", None, None
        elif status == "skipped":
            log.status = "skipped"
            r.status, r.skip_reason = "skipped", reason
        elif retry:
            log.status = "queued"
            r.status, r.error = "pending", (reason or "")[:300]
            r.next_attempt_at = now + timedelta(seconds=min(3600, 60 * 2 ** (attempts - 1)))
        else:
            log.status = "failed"                                        # permanent / out of attempts = dead letter, retry by hand
            r.status, r.error = "failed", (reason or "")[:300]
        r.locked_at = None
        db.commit()


# ── tick: scheduler + worker ────────────────────────────────────────────────────────────────
def _finish_campaigns(db: Session, ids: set[int]) -> None:
    for cid in ids:
        c = db.get(ReminderCampaign, cid)
        if c is None or c.status not in ACTIVE_CAMPAIGN:
            continue
        open_n = db.query(ReminderRecipient.id).filter(ReminderRecipient.campaign_id == cid,
                                                       ReminderRecipient.status.in_(("pending", "processing"))).count()
        if open_n == 0:
            c.status, c.completed_at = "completed", utcnow()
    db.commit()


def promote_scheduled(session_factory, now: datetime) -> int:
    n = 0
    with session_factory() as db:
        for c in db.query(ReminderCampaign).filter(ReminderCampaign.status == "scheduled", ReminderCampaign.scheduled_at <= now).all():
            t = TenantScope(db, c.client_id)
            rs = get_settings(t)
            c.status = "queued"
            materialize_all(t, c, rs, now)
            n += 1
        db.commit()
    return n


def recover_stale(session_factory, now: datetime) -> None:
    with session_factory() as db:
        for r in db.query(ReminderRecipient).filter(ReminderRecipient.status == "processing",
                                                    ReminderRecipient.locked_at < now - timedelta(minutes=STALE_MINUTES)).all():
            r.status, r.locked_at = "pending", None
        db.commit()


def process_pending(session_factory, now: datetime | None = None, sleep=time.sleep) -> int:
    now = now or utcnow()
    done = 0
    with session_factory() as db:
        tenants = [row[0] for row in db.query(ReminderCampaign.client_id).filter(ReminderCampaign.status.in_(ACTIVE_CAMPAIGN)).distinct().all()]
    for cid in tenants:                                                  # one small batch per shop per pass = no shop starves another
        with session_factory() as db:
            q = (db.query(ReminderRecipient).join(ReminderCampaign, ReminderCampaign.id == ReminderRecipient.campaign_id)
                 .filter(ReminderRecipient.client_id == cid, ReminderCampaign.status.in_(ACTIVE_CAMPAIGN),
                         ReminderRecipient.status == "pending",
                         or_(ReminderRecipient.next_attempt_at.is_(None), ReminderRecipient.next_attempt_at <= now))
                 .order_by(ReminderRecipient.id).limit(BATCH_PER_TENANT))
            if db.get_bind().dialect.name == "postgresql":
                q = q.with_for_update(skip_locked=True, of=ReminderRecipient)
            rows = q.all()
            ids, camps = [r.id for r in rows], {r.campaign_id for r in rows}
            for r in rows:
                r.status, r.locked_at = "processing", now
                c = db.get(ReminderCampaign, r.campaign_id)
                if c.status == "queued":
                    c.status, c.started_at = "processing", c.started_at or now
            db.commit()
        for rid in ids:
            try:
                _process_one(rid, session_factory, now, sleep)
            except Exception:
                logger.exception("reminder recipient %s failed unexpectedly", rid)
                with session_factory() as db:
                    r = db.get(ReminderRecipient, rid)
                    if r is not None and r.status == "processing":
                        r.status, r.error, r.locked_at = "failed", "Unexpected error. See server log.", None
                        db.commit()
            done += 1
        with session_factory() as db:
            _finish_campaigns(db, camps | {c[0] for c in db.query(ReminderCampaign.id).filter(ReminderCampaign.client_id == cid, ReminderCampaign.status.in_(ACTIVE_CAMPAIGN)).all()})
    return done


def _rule_matches(rule: ReminderRule, days_overdue: int) -> bool:
    if rule.trigger == "before_due":
        return days_overdue == -int(rule.offset_days)
    if rule.trigger == "on_due":
        return days_overdue == 0
    if days_overdue == rule.offset_days:
        return True
    return bool(rule.repeat_days and rule.repeat_days > 0 and days_overdue > rule.offset_days and (days_overdue - rule.offset_days) % rule.repeat_days == 0)


def evaluate_rules(session_factory, now: datetime | None = None) -> int:
    """Creates at most one automatic campaign per rule per shop-local day (idempotency key auto:<rule>:<date>). Returns campaigns created."""
    now = now or utcnow()
    made = 0
    with session_factory() as db:
        shop_ids = [row[0] for row in db.query(ReminderSettings.client_id).filter(ReminderSettings.automation_on.is_(True)).all()]
    for cid in shop_ids:
        with session_factory() as db:
            t = TenantScope(db, cid)
            client = db.get(Client, cid)
            rs = t.query(ReminderSettings).first()
            if rs is None or client is None or client.status == "suspended" or client.is_expired:
                continue
            tz = tz_of(rs)
            local = now.astimezone(tz)
            if str(local.weekday()) not in (rs.active_days or "").split(","):
                continue
            if local.time() < parse_hhmm(rs.send_time, "10:00") or in_quiet_hours(rs, now):
                continue
            today = local.date()
            cust = None
            for rule in t.query(ReminderRule).filter_by(enabled=True).all():
                if rule.last_run_on == today:
                    continue
                cust = cust if cust is not None else find_customers(t, rs, now)
                eligible = {p: o.name for p, o in cust.items() if any(_rule_matches(rule, i.days_overdue) for i in o.invoices)}
                gap_cut = now - timedelta(days=rs.min_gap_days)
                stats = reminder_stats(t, eligible.keys())
                auto_counts = dict((p, n) for p, n in (
                    t.db.query(NotificationLog.customer_phone, func.count(NotificationLog.id))
                    .join(ReminderCampaign, ReminderCampaign.id == NotificationLog.campaign_id)
                    .filter(NotificationLog.client_id == cid, NotificationLog.kind == "reminder", NotificationLog.status.in_(SENT_OK),
                            ReminderCampaign.kind == "automation", NotificationLog.customer_phone.in_(list(eligible) or [""]))
                    .group_by(NotificationLog.customer_phone).all()))
                eligible = {p: n for p, n in eligible.items()
                            if auto_counts.get(p, 0) < rs.max_reminders and not (stats.get(p, (0, None))[1] and stats[p][1] > gap_cut)}
                rule.last_run_on = today
                if eligible:
                    ch = rule.channel
                    try:
                        c, _ = create_campaign(t, rs, now, user_id=None, name=f"Auto: {rule.name}", audience="selected", phones=list(eligible),
                                               email=ch in ("email", "both"), whatsapp=ch in ("whatsapp", "both"), schedule_at=None,
                                               as_draft=False, templates={}, attach_invoices=rs.attach_invoices,
                                               key=f"auto:{rule.id}:{today.isoformat()}", force=True, confirm_large=True, kind="automation",
                                               rule_id=rule.id, status_override="awaiting_approval" if rs.require_approval else "queued")
                        made += 1
                    except IntegrityError:
                        db.rollback()
                        continue
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
    return made


def tick(session_factory, now: datetime | None = None, sleep=time.sleep) -> dict:
    now = now or utcnow()
    recover_stale(session_factory, now)
    promoted = promote_scheduled(session_factory, now)
    created = evaluate_rules(session_factory, now)
    sent = process_pending(session_factory, now, sleep)
    return {"promoted": promoted, "auto_campaigns": created, "processed": sent}


# ── provider events (webhook) ───────────────────────────────────────────────────────────────
_EVENT_STATUS = {"email.delivered": "delivered", "email.bounced": "bounced", "email.complained": "complained", "email.failed": "failed"}
_RANK = {"queued": 0, "sending": 1, "sent": 2, "delivered": 3, "failed": 3, "bounced": 4, "complained": 5}


def apply_provider_event(db: Session, event_type: str, provider_id: str) -> bool:
    """Updates the matching log + recipient. Never downgrades (delivered never goes back to sent). Unknown ids are ignored."""
    new = _EVENT_STATUS.get(event_type)
    if not new or not provider_id:
        return False
    log = db.query(NotificationLog).filter(NotificationLog.provider_message_id == provider_id).first()
    if log is None:
        return False
    if _RANK.get(new, 0) > _RANK.get(log.status, 0):
        log.status = new
        if new == "delivered":
            log.delivered_at = utcnow()
        if new in ("bounced", "failed"):
            log.error = f"Provider reported: {new}"
        for r in db.query(ReminderRecipient).filter(ReminderRecipient.log_id == log.id).all():
            r.status = new
        if new == "complained" and log.customer_phone:
            ct = db.query(CustomerContact).filter_by(client_id=log.client_id, phone=log.customer_phone).first()
            if ct and not ct.email_opt_out:
                ct.email_opt_out, ct.opt_out_at = True, utcnow()
    db.commit()
    return True
