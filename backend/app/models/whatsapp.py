"""
WhatsApp enquiry bot models (migration 0006). Both tables are tenant-scoped (client_id).

WhatsAppConnection: one row per shop = that shop's WhatsApp Business number. `phone_number_id` (Meta's id for the
number, NOT the phone number) is the ROUTING KEY: an incoming webhook carries it, and it decides whose inventory is
searched. It is therefore unique across ALL shops. The access token is stored encrypted (core/whatsapp.py).

WhatsAppMessage: one row per inbound / outbound message. Its unique (client_id, wa_message_id) is the dedupe lock:
Meta re-delivers a webhook when it does not get a quick 200, and every extra reply is a billed message.
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text, UniqueConstraint

from app.database import Base
from app.models.tenant import TenantMixin


def _now():
    return datetime.now(timezone.utc)


class WhatsAppConnection(Base, TenantMixin):
    __tablename__ = "whatsapp_connections"

    id                   = Column(Integer, primary_key=True)
    phone_number_id      = Column(String(40), nullable=False)
    waba_id              = Column(String(40))
    display_phone_number = Column(String(40))
    verified_name        = Column(String(200))
    access_token_enc     = Column(Text)                       # Fernet token; never returned by any API
    token_hint           = Column(String(10))                 # last 4 characters, for the UI only
    is_enabled           = Column(Boolean, nullable=False, default=False)
    show_price           = Column(Boolean, nullable=False, default=True)
    show_quantity        = Column(Boolean, nullable=False, default=False)   # False = "In stock" / "Low stock" only
    daily_reply_limit    = Column(Integer, nullable=False, default=200)     # rolling 24 h cap on replies (each is billable)
    last_webhook_at      = Column(DateTime(timezone=True))
    created_at           = Column(DateTime(timezone=True), default=_now)
    updated_at           = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (
        UniqueConstraint("client_id", name="uq_whatsapp_one_number_per_client"),
        UniqueConstraint("phone_number_id", name="uq_whatsapp_phone_number_id"),
    )


class WhatsAppMessage(Base, TenantMixin):
    __tablename__ = "whatsapp_messages"

    id            = Column(Integer, primary_key=True)
    wa_message_id = Column(String(200), nullable=False)   # Meta's wamid; outbound rows use "out:<wamid>"
    direction     = Column(String(3), nullable=False)      # in | out
    customer_wa_id = Column(String(30), nullable=False, index=True)
    body          = Column(Text)                            # truncated to 1000 chars
    outcome       = Column(String(30))                      # answered | no_match | help | rate_limited | inactive | unsupported | error | sent
    error         = Column(String(300))
    created_at    = Column(DateTime(timezone=True), default=_now, index=True)

    __table_args__ = (
        UniqueConstraint("client_id", "wa_message_id", name="uq_whatsapp_msg_per_client"),
    )
