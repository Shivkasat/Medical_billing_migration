from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Index

from app.database import Base


class GmailConnection(Base):
    __tablename__ = "gmail_connections"

    client_id = Column(Integer, ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True)
    subject = Column(String(255), nullable=False)
    address = Column(String(254), nullable=False)
    refresh_ciphertext = Column(Text)
    auto_invoice = Column(Boolean, nullable=False, default=False, server_default="false")
    connected_at = Column(DateTime(timezone=True), nullable=False)


class GmailAuthorization(Base):
    __tablename__ = "gmail_authorizations"

    state_hash = Column(String(64), primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("tenant_users.id", ondelete="CASCADE"), nullable=False)
    verifier_ciphertext = Column(Text, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class GmailPolicy(Base):
    __tablename__ = "gmail_policies"

    client_id = Column(Integer, ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True)
    settings_json = Column(JSON, nullable=False)


class GmailSubmission(Base):
    __tablename__ = "gmail_submissions"

    id = Column(Integer, primary_key=True)
    client_id = Column(Integer, ForeignKey("clients.id", ondelete="CASCADE"), nullable=False)
    subject = Column(String(255), nullable=False)
    request_id = Column(String(160), nullable=False)
    reserved_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(12), nullable=False)
    provider_id = Column(String(120))

    __table_args__ = (
        UniqueConstraint("client_id", "request_id", name="uq_gmail_submission_client_request"),
        Index("ix_gmail_submission_account_time", "subject", "reserved_at"),
    )
