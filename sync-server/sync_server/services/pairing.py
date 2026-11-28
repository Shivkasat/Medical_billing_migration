"""Optional server-checked pairing code (S5e, R18). OFF by default: a store without a `tenant_pairing` row behaves exactly as in S5d.

With a code set by the OWNER (ops API, owner role), a NEW device (a licence device that has never registered) must present it in `POST /v1/devices/register`.
Devices that are already registered are not asked again (the code gates ADDING a device, not daily sync). Only a salted scrypt hash is kept; the code is never
logged, audited or returned. Wrong codes are counted in the audit log (survives the refused request) and lock the store's registrations for a while.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import errors as E
from ..models import AuditLog, TenantPairing
from . import audit

MIN_LEN, MAX_LEN = 6, 64
MAX_FAILURES, WINDOW = 10, timedelta(minutes=15)      # 10 wrong codes in 15 minutes lock new registrations of the store until the window passes


def _hash(code: str, salt: bytes) -> str:
    return hashlib.scrypt(code.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()


def valid_shape(code: str | None) -> bool:
    return isinstance(code, str) and MIN_LEN <= len(code) <= MAX_LEN and not any(c.isspace() for c in code)


def describe(s: Session, tenant_id: str) -> dict:
    row = s.get(TenantPairing, tenant_id)
    return {"required": row is not None, "updated_at": row.updated_at.isoformat().replace("+00:00", "Z") if row else None, "updated_by": row.updated_by if row else None}


def set_code(s: Session, tenant_id: str, code: str, actor: str, now: datetime) -> dict:
    if not valid_shape(code):
        raise E.InvalidRequest(f"The pairing code must be {MIN_LEN} to {MAX_LEN} characters without spaces.")
    salt = os.urandom(16)
    row = s.get(TenantPairing, tenant_id)
    if row is None:
        s.add(TenantPairing(tenant_id=tenant_id, salt=salt.hex(), code_hash=_hash(code, salt), updated_at=now, updated_by=actor[:64]))
    else:
        row.salt, row.code_hash, row.updated_at, row.updated_by = salt.hex(), _hash(code, salt), now, actor[:64]
    audit.record(s, now, tenant_id, actor, "pairing_code_set", None)           # never the code
    s.flush()
    return describe(s, tenant_id)


def clear(s: Session, tenant_id: str, actor: str, now: datetime) -> dict:
    row = s.get(TenantPairing, tenant_id)
    if row is not None:
        s.delete(row)
        audit.record(s, now, tenant_id, actor, "pairing_code_cleared", None)
    s.flush()
    return describe(s, tenant_id)


def failures_in_window(s: Session, tenant_id: str, now: datetime) -> int:
    return int(s.execute(select(func.count()).select_from(AuditLog).where(AuditLog.tenant_id == tenant_id, AuditLog.action == "pairing_failed", AuditLog.at >= now - WINDOW)).scalar_one())


def check(s: Session, tenant_id: str, code: str | None, now: datetime) -> None:
    """Raise unless the store has no pairing code, or `code` is the right one. Called for NEW devices only."""
    row = s.get(TenantPairing, tenant_id)
    if row is None:
        return
    if failures_in_window(s, tenant_id, now) >= MAX_FAILURES:
        raise E.PairingLocked(details={"retry_after": int(WINDOW.total_seconds())}, headers={"Retry-After": str(int(WINDOW.total_seconds()))})
    if code is None or code == "":
        raise E.PairingRequired()
    if not valid_shape(code) or not hmac.compare_digest(_hash(code, bytes.fromhex(row.salt)), row.code_hash):
        raise E.PairingInvalid()


def record_failure(s: Session, tenant_id: str, licence_device_id, now: datetime, why: str) -> None:
    audit.record(s, now, tenant_id, f"device:{licence_device_id}", "pairing_failed", {"why": why})
