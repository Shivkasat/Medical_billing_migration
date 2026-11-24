"""Void instead of delete for ledger documents (S5d, R7, D16 C). Only in mode `sync`: the cloud keeps its physical deletes (D5, cloud behaviour unchanged).

A voided document keeps every row (header, lines, payments) and its number, gets `voided_at`, `voided_by_device`, `void_reason`, and is hidden from ORM queries
(app/sync/capture.py `_hide_voided`), so reports and lists exclude it while the audit trail keeps it. Stock for a voided bill / sale is put right by the movements the caller
writes (reversal rows) - this helper only writes the marker, which travels as a normal document correction.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core import numbering


def enabled() -> bool:
    return numbering.enabled()


def soft_delete(db: Session, obj, reason: str) -> bool:
    """-> True when the document was voided (the caller must NOT delete it); False when this mode deletes physically (the caller deletes as before)."""
    if not enabled() or not hasattr(obj, "voided_at"):
        return False
    from app.models.sync import DeviceInfo
    from sqlalchemy import select
    dev = db.execute(select(DeviceInfo.device_id).order_by(DeviceInfo.id).limit(1)).scalar_one_or_none()
    obj.voided_at = datetime.now(timezone.utc)
    obj.voided_by_device = dev
    obj.void_reason = (reason or "voided")[:120]
    return True
