"""The ONLY data this service stores: counters. No token, no device id, no IP, no recipient, no message text, no image, no provider id."""
from __future__ import annotations

from sqlalchemy import BigInteger, Column, Integer, String
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class UsageCounter(Base):
    __tablename__ = "usage_counters"
    tenant_id = Column(String(20), primary_key=True)        # store id (= clients.client_code on the desktop)
    endpoint = Column(String(16), primary_key=True)         # bill_scan | email | whatsapp
    period = Column(String(8), primary_key=True)            # minute | day | month
    period_start = Column(BigInteger, primary_key=True)     # UTC epoch seconds of the period start
    count = Column(Integer, nullable=False, default=0)


# The complete list of stored columns. A test compares the real table with this tuple.
STORED_COLUMNS = ("tenant_id", "endpoint", "period", "period_start", "count")
