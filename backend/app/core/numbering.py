"""Collision-free document numbers for the SYNC product (S5d, R2, D5, D15.8).

`INV-<DEV>-YYYYMMDD-NNNN` / `REF-<DEV>-YYYYMMDD-NNNN`: <DEV> is the short code the sync server gave this device at registration (A, B, ...), so two devices can never issue the
same number at the same time. INV and REF share ONE sequence per device per day (the K29 rule of the legacy generator).

Rules:
* only in mode `sync` (or MEDVERSE_SYNC_NUMBERING=1 in tests). Cloud, single and LAN keep `INV-YYYYMMDD-NNNN` exactly (D5). This module imports nothing from app.sync.
* a device that has no code yet (never registered: first start, or offline since install) keeps issuing the legacy number: billing must never wait for a server. The rare clash of two
  such numbers is handled by the display number (models/sync.py `display_invoice_no`, apply.py), never by renaming a printed number.
* the counter row is written in the SAME transaction as the sale: a rolled-back bill burns no number, a crash never repeats one. The next number is
  max(counter row, highest number already in `sales` for this device and day) + 1, so a lost / restored counter row can never repeat a number that exists.
* after a restore of an old backup was DETECTED (state `numbering_gap`) and until the owner's recovery restored the numbering state, numbers start at GAP_BASE (9000) for the day,
  far away from the numbers the device issued before the backup was taken and has not seen again (R5).
"""
from __future__ import annotations

import os
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings

GAP_BASE = 9000


def enabled() -> bool:
    return settings.deploy_mode == "sync" or os.environ.get("MEDVERSE_SYNC_NUMBERING") == "1"


def device_code(db: Session) -> str | None:
    from app.models.sync import DeviceInfo
    return db.execute(select(DeviceInfo.device_code).order_by(DeviceInfo.id).limit(1)).scalar_one_or_none() or None


def _gap(db: Session) -> bool:
    from app.models.sync import SyncState
    row = db.get(SyncState, "numbering_gap")
    return bool(row and row.value)


def highest_issued(db: Session, client_id: int, code: str, day: str) -> int:
    """The highest NNNN among this device's INV / REF numbers of the day (internal keys and display numbers)."""
    from app.models.business import Sale
    top = 0
    for kind in ("INV", "REF"):
        prefix = f"{kind}-{code}-{day}-"
        for col in (Sale.invoice_no, Sale.display_invoice_no):
            for (no,) in db.execute(select(col).where(Sale.client_id == client_id, col.like(prefix + "%")), execution_options={"include_voided": True}).all():     # a voided bill's number is spent too
                tail = (no or "")[len(prefix):].split("~")[0]
                if tail.isdigit():
                    top = max(top, int(tail))
    return top


def next_number(db: Session, client_id: int, kind: str, today: date, *, reserve: bool = True) -> str | None:
    """-> the next number, or None when this device has no code (the caller then issues the legacy number)."""
    from app.models.sync import NumberingCounter
    code = device_code(db)
    if not code:
        return None
    day = today.strftime("%Y%m%d")
    row = db.execute(select(NumberingCounter).where(NumberingCounter.client_id == client_id, NumberingCounter.scope == code, NumberingCounter.day == day)
                     .with_for_update()).scalar_one_or_none()
    base = max(row.last_no if row else 0, highest_issued(db, client_id, code, day), (GAP_BASE - 1) if _gap(db) else 0)
    n = base + 1
    if reserve:
        if row is None:
            db.add(NumberingCounter(client_id=client_id, scope=code, day=day, last_no=n))
        else:
            row.last_no = n
        db.flush()
    return f"{kind}-{code}-{day}-{n:04d}"


def restore_counters(db: Session, client_id: int, code: str) -> dict[str, int]:
    """After a recovery (own events pulled back): put every day's counter at the highest number found in `sales`. Returns {day: last_no}."""
    from app.models.business import Sale
    from app.models.sync import NumberingCounter
    seen: dict[str, int] = {}
    for kind in ("INV", "REF"):
        prefix = f"{kind}-{code}-"
        for (no,) in db.execute(select(Sale.display_invoice_no).where(Sale.client_id == client_id, Sale.display_invoice_no.like(prefix + "%")), execution_options={"include_voided": True}).all():
            parts = (no or "").split("-")
            if len(parts) == 4 and parts[2].isdigit() and parts[3].split("~")[0].isdigit():
                seen[parts[2]] = max(seen.get(parts[2], 0), int(parts[3].split("~")[0]))
    for day, top in seen.items():
        row = db.get(NumberingCounter, (client_id, code, day))
        if row is None:
            db.add(NumberingCounter(client_id=client_id, scope=code, day=day, last_no=top))
        elif row.last_no < top:
            row.last_no = top
    db.flush()
    return seen
