"""Persistent Gmail invoice jobs, shared by the worker and the notification API."""
import logging
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.core import email_provider as ep, email_render as er, gmail, reminders as rem
from app.core.tenancy import TenantScope
from app.database import SessionLocal
from app.models.business import Sale, SalePayment
from app.models.gmail import GmailConnection
from app.models.notifications import CustomerContact, NotificationLog


def paid_total(t: TenantScope, sale: Sale) -> float:
    s = t.db.query(func.coalesce(func.sum(SalePayment.amount), 0)).filter(SalePayment.client_id == t.client_id, SalePayment.sale_id == sale.id).scalar()
    return round(max(float(s or 0), float(sale.amount_paid or 0)), 2)


def queue_invoice(t, sale, to, *, source="manual", previous=None):
    """Write only the delivery intent. The worker renders the invoice and sends it."""
    key = f"gmail-inv:{sale.id}:{gmail.digest(to)}"
    log = previous or t.create(NotificationLog, channel="email", kind="invoice", sale_id=sale.id,
                           customer_phone=sale.customer_phone, customer_name=sale.customer_name, attempts=0)
    log.to_address, log.subject, log.status, log.idempotency_key = to, f"Invoice {sale.invoice_no}"[:250], "queued", key
    log.next_attempt_at, log.error, log.gmail_source = rem.utcnow(), None, source
    return log


def queue_automatic_invoice(client_id, sale_id):
    try:
        _enqueue_after_sale(client_id, sale_id)
    except Exception as exc:
        logging.getLogger("billing.gmail").warning("Automatic invoice enqueue failed (%s)", type(exc).__name__)


def _enqueue_after_sale(client_id, sale_id):
    with SessionLocal() as db:
        if not settings.email_enabled or not gmail.oauth_config() or settings.email_dry_run:
            return
        account = db.get(GmailConnection, client_id)
        if not account or not account.auto_invoice or not account.refresh_ciphertext:
            return
        policy = gmail.policy_for(db, client_id)
        if not (policy.enabled and policy.invoice and policy.automatic):
            return
        tenant = TenantScope(db, client_id)
        sale = tenant.query(Sale).filter_by(id=sale_id).first()
        if sale is None or sale.voided_at is not None or not sale.customer_phone or float(sale.grand_total or 0) <= 0:
            return
        contact = tenant.query(CustomerContact).filter_by(phone=sale.customer_phone).first()
        to = ep.normalize_email(contact.email) if contact and not contact.email_opt_out else None
        if not to:
            return
        queue_invoice(tenant, sale, to, source="automatic")
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


def process_gmail_invoices(session_factory=SessionLocal, batch_size=20):
    """Claim durable invoice jobs. Gmail reservations make stale claims safe to recover."""
    for _ in range(batch_size):
        now = rem.utcnow()
        with session_factory() as db:
            if db.bind.dialect.name != "postgresql":
                return
            job = db.query(NotificationLog).filter(NotificationLog.idempotency_key.like("gmail-inv:%"),
                ((NotificationLog.status == "queued") & (NotificationLog.next_attempt_at <= now)) |
                ((NotificationLog.status == "sending") & (NotificationLog.updated_at < now - timedelta(minutes=10))))\
                .order_by(NotificationLog.id).with_for_update(skip_locked=True).first()
            if not job:
                return
            job.status, job.attempts = "sending", job.attempts + 1
            job_id, client_id, sale_id = job.id, job.client_id, job.sale_id
            key, to, attempts, source = job.idempotency_key, job.to_address, job.attempts, job.gmail_source or "manual"
            db.commit()
        status, reason, provider_id = "failed", None, None
        try:
            with session_factory() as db:
                tenant = TenantScope(db, client_id)
                sale = tenant.query(Sale).filter_by(id=sale_id).first()
                if sale is None or sale.voided_at is not None:
                    raise ep.EmailSkipped("invoice_unavailable", "Invoice is unavailable or voided.")
                shop, paid, items = rem.shop_for_email(tenant), paid_total(tenant, sale), list(sale.items)
                subject, html, body = er.render_invoice_email(shop, sale, items, paid, True)
                pdf = er.build_invoice_pdf(shop, sale, items, paid)
                message = ep.OutgoingEmail(to, subject, html, body, [ep.Attachment(f"{sale.invoice_no}.pdf", pdf)], idempotency_key=key)
            provider_id = gmail.send(client_id, message, category="invoice", source=source)
            status = "sent"
        except ep.EmailSkipped as exc:
            status, reason = "skipped", exc.message
        except ep.EmailError as exc:
            status = "queued" if exc.transient and attempts < settings.email_max_attempts else "failed"
            reason = exc.message
        except Exception:
            reason = "The queued invoice could not be processed. Check email history before retrying."
        with session_factory() as db:
            job = db.get(NotificationLog, job_id)
            job.status, job.error, job.provider_message_id = status, reason, provider_id
            job.sent_at = rem.utcnow() if status == "sent" else None
            job.next_attempt_at = rem.utcnow() + timedelta(seconds=min(3600, 60 * 2 ** (attempts - 1))) if status == "queued" else None
            db.commit()
