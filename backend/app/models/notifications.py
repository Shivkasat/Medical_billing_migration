"""
Email invoices + payment reminders (migration 0007_email_reminders). Every table is tenant-scoped (client_id).

NO outstanding amount is stored anywhere: it is always recomputed from sales + sale_payments (core/outstanding.py), so it
can never disagree with the Ledger. Customers stay plain phone strings (same rule as sales / ledger), so the e-mail address
lives in its own small table keyed by that exact phone string - it works for Config customers AND for customers that only
exist because of bills.

CustomerContact   phone -> email (+ opt-out). Unique (client_id, phone).
NotificationLog   one row per message attempt target (email or WhatsApp): invoice or reminder. Provider id, attempts, error.
ReminderSettings  one row per shop: templates, language, timezone, send time, quiet hours, limits, automation switch.
ReminderRule      automation rule: "3 days overdue -> email" (trigger + offset + channel + optional repeat).
ReminderCampaign  one bulk / selected / scheduled / automatic run. Unique (client_id, idempotency_key) = no double send.
ReminderRecipient one customer x one channel inside a campaign, with its own status, attempts and backoff.
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint

from app.database import Base
from app.models.tenant import TenantMixin


def _now():
    return datetime.now(timezone.utc)


class CustomerContact(Base, TenantMixin):
    __tablename__ = "customer_contacts"

    id            = Column(Integer, primary_key=True)
    phone         = Column(String(20), nullable=False)          # EXACT string used on sales.customer_phone
    email         = Column(String(254))
    email_opt_out = Column(Boolean, nullable=False, default=False)   # customer asked not to get reminders (bulk / automatic skip them)
    opt_out_at    = Column(DateTime(timezone=True))
    created_at    = Column(DateTime(timezone=True), default=_now)
    updated_at    = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (UniqueConstraint("client_id", "phone", name="uq_contact_phone_per_client"),)


class NotificationLog(Base, TenantMixin):
    __tablename__ = "notification_logs"

    id                  = Column(Integer, primary_key=True)
    channel             = Column(String(10), nullable=False)    # email | whatsapp
    kind                = Column(String(10), nullable=False)    # invoice | reminder | test
    sale_id             = Column(Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True, index=True)
    campaign_id         = Column(Integer, ForeignKey("reminder_campaigns.id", ondelete="SET NULL"), nullable=True, index=True)
    customer_phone      = Column(String(20), index=True)
    customer_name       = Column(String(120))
    to_address          = Column(String(254))                   # email address or WhatsApp number
    subject             = Column(String(250))
    status              = Column(String(12), nullable=False, default="queued", index=True)
    # queued | sending | sent | delivered | bounced | complained | failed | skipped   ("sent" = provider ACCEPTED it, nothing more)
    provider_message_id = Column(String(120), index=True)
    attempts            = Column(Integer, nullable=False, default=0)
    error               = Column(String(300))
    idempotency_key     = Column(String(160))
    created_at          = Column(DateTime(timezone=True), default=_now, index=True)
    sent_at             = Column(DateTime(timezone=True))
    next_attempt_at     = Column(DateTime(timezone=True))        # queued Gmail invoices
    gmail_source        = Column(String(12))                     # manual | automatic
    delivered_at        = Column(DateTime(timezone=True))
    updated_at          = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (UniqueConstraint("client_id", "idempotency_key", name="uq_notification_idem_per_client"),)


class ReminderSettings(Base, TenantMixin):
    __tablename__ = "reminder_settings"

    id               = Column(Integer, primary_key=True)
    automation_on    = Column(Boolean, nullable=False, default=False)
    channel_email    = Column(Boolean, nullable=False, default=True)
    channel_whatsapp = Column(Boolean, nullable=False, default=False)
    credit_days      = Column(Integer, nullable=False, default=0)       # no due date exists on bills: due = bill date + credit_days
    language         = Column(String(2), nullable=False, default="en")  # en | hi (one language per shop)
    subject_tpl      = Column(String(200))
    greeting_tpl     = Column(String(200))
    body_tpl         = Column(Text)
    signature_tpl    = Column(Text)
    attach_invoices  = Column(Boolean, nullable=False, default=False)
    timezone         = Column(String(50), nullable=False, default="Asia/Kolkata")
    send_time        = Column(String(5), nullable=False, default="10:00")      # HH:MM, shop-local
    active_days      = Column(String(20), nullable=False, default="0,1,2,3,4,5,6")   # Mon=0 .. Sun=6
    max_reminders    = Column(Integer, nullable=False, default=3)       # per customer, automatic ones
    min_gap_days     = Column(Integer, nullable=False, default=7)
    daily_limit      = Column(Integer, nullable=False, default=100)     # automatic messages per day
    quiet_start      = Column(String(5), nullable=False, default="21:00")
    quiet_end        = Column(String(5), nullable=False, default="09:00")
    require_approval = Column(Boolean, nullable=False, default=False)
    created_at       = Column(DateTime(timezone=True), default=_now)
    updated_at       = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (UniqueConstraint("client_id", name="uq_reminder_settings_per_client"),)


class ReminderRule(Base, TenantMixin):
    __tablename__ = "reminder_rules"

    id           = Column(Integer, primary_key=True)
    name         = Column(String(120), nullable=False)
    trigger      = Column(String(12), nullable=False)               # before_due | on_due | after_due
    offset_days  = Column(Integer, nullable=False, default=0)
    repeat_days  = Column(Integer)                                  # after_due only: also fire every N days after the offset
    channel      = Column(String(10), nullable=False, default="email")   # email | whatsapp | both
    enabled      = Column(Boolean, nullable=False, default=True)
    last_run_on  = Column(Date)                                     # shop-local date of the last evaluation
    created_at   = Column(DateTime(timezone=True), default=_now)
    updated_at   = Column(DateTime(timezone=True), default=_now, onupdate=_now)


class ReminderCampaign(Base, TenantMixin):
    __tablename__ = "reminder_campaigns"

    id              = Column(Integer, primary_key=True)
    name            = Column(String(120), nullable=False)
    kind            = Column(String(10), nullable=False, default="manual")      # manual | automation
    audience        = Column(String(10), nullable=False, default="selected")    # all | selected
    status          = Column(String(18), nullable=False, default="queued", index=True)
    # draft | scheduled | awaiting_approval | queued | processing | completed | cancelled
    channel_email    = Column(Boolean, nullable=False, default=True)
    channel_whatsapp = Column(Boolean, nullable=False, default=False)
    scheduled_at    = Column(DateTime(timezone=True), index=True)               # UTC
    rule_id         = Column(Integer, ForeignKey("reminder_rules.id", ondelete="SET NULL"), nullable=True)
    idempotency_key = Column(String(120), nullable=False)
    template_json   = Column(Text)                                              # optional per-campaign subject/greeting/body/signature
    attach_invoices = Column(Boolean, nullable=False, default=False)
    created_by      = Column(Integer, ForeignKey("tenant_users.id", ondelete="SET NULL"), nullable=True)
    started_at      = Column(DateTime(timezone=True))
    completed_at    = Column(DateTime(timezone=True))
    created_at      = Column(DateTime(timezone=True), default=_now)
    updated_at      = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (UniqueConstraint("client_id", "idempotency_key", name="uq_campaign_idem_per_client"),)


class ReminderRecipient(Base, TenantMixin):
    __tablename__ = "reminder_recipients"

    id               = Column(Integer, primary_key=True)
    campaign_id      = Column(Integer, ForeignKey("reminder_campaigns.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_phone   = Column(String(20), nullable=False)
    customer_name    = Column(String(120))
    channel          = Column(String(10), nullable=False)                       # email | whatsapp
    status           = Column(String(12), nullable=False, default="pending", index=True)
    # pending | processing | sent | delivered | bounced | complained | failed | skipped
    skip_reason      = Column(String(60))
    amount_snapshot  = Column(Float)                                            # for display only, recomputed before sending
    attempts         = Column(Integer, nullable=False, default=0)
    send_round       = Column(Integer, nullable=False, default=0)               # +1 on manual retry => new provider idempotency key
    next_attempt_at  = Column(DateTime(timezone=True))
    locked_at        = Column(DateTime(timezone=True))
    log_id           = Column(Integer, ForeignKey("notification_logs.id", ondelete="SET NULL"), nullable=True)
    error            = Column(String(300))
    updated_at       = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (UniqueConstraint("campaign_id", "customer_phone", "channel", name="uq_recipient_per_campaign_channel"),)
