"""Read-only sync status (for the owner screen of S5e and for tests). No secrets, no payloads."""
from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.sync import SyncConflict, SyncInbox, SyncLog, SyncOutbox
from app.sync import capture
from app.sync.agent import MAX_ATTEMPTS


def status(db: Session, *, mode: str = "sync", agent_running: bool = False) -> dict:
    info = capture.device_info(db)
    pending = db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts < MAX_ATTEMPTS)).scalar_one()
    parked = db.execute(select(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts >= MAX_ATTEMPTS).order_by(SyncOutbox.id).limit(5)).scalars().all()
    parked_n = db.execute(select(func.count()).select_from(SyncOutbox).where(SyncOutbox.pushed_at.is_(None), SyncOutbox.attempts >= MAX_ATTEMPTS)).scalar_one()
    last_push = db.execute(select(func.max(SyncOutbox.pushed_at))).scalar_one()
    last_error = db.execute(select(SyncLog).where(SyncLog.level == "error").order_by(SyncLog.id.desc()).limit(1)).scalar_one_or_none()
    return {
        "mode": mode, "agent_running": agent_running, "device_id": str(info.device_id), "device_code": info.device_code,
        "registered": capture.get_state(db, "registered") == str(info.device_id), "blocked": capture.get_state(db, "blocked"),
        "pending_events": pending, "parked_events": parked_n,
        "parked": [{"event_type": o.event_type, "event_uuid": str(o.event_uuid), "reason": o.last_error} for o in parked],
        "last_push_at": last_push.isoformat() if last_push else None, "last_pull_at": capture.get_state(db, "last_pull_at"),
        "pull_cursor": int(capture.get_state(db, "pull_cursor", 0) or 0),
        "inbox_waiting": db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status == "received")).scalar_one(),
        "inbox_waiting_upgrade": db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status == "wait_upgrade")).scalar_one(),
        "inbox_failed": db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status == "failed")).scalar_one(),
        "conflicts": db.execute(select(func.count()).select_from(SyncConflict)).scalar_one(),
        "onboarding_state": capture.get_state(db, "onboarding_state"), "onboarding_role": capture.get_state(db, "onboarding_role"),
        "merge": _merge_block(db), "recovery": {"needed": capture.get_state(db, "recovery_needed"), "server_own_events": capture.get_state(db, "server_own_events")},
        "conflicts_open": db.execute(select(func.count()).select_from(SyncConflict).where(SyncConflict.resolved_at.is_(None))).scalar_one(),
        "document_conflicts_pending": db.execute(select(func.count()).select_from(SyncInbox).where(SyncInbox.status == 'conflict', SyncInbox.event_type.in_(('sale.corrected', 'purchase.corrected')))).scalar_one(),
        "conflicts_by_resolution": {r or "none": n for r, n in db.execute(select(SyncConflict.resolution, func.count()).group_by(SyncConflict.resolution)).all()},
        "inbox_stuck": [{"event_type": r[0], "event_uuid": str(r[1]), "status": r[2], "reason": r[3]} for r in db.execute(
            select(SyncInbox.event_type, SyncInbox.event_uuid, SyncInbox.status, SyncInbox.error).where(SyncInbox.status.in_(("failed", "wait_upgrade", "merge_hold"))).order_by(SyncInbox.id).limit(10)).all()],
        "clock_suspect_events": db.execute(select(func.count()).select_from(SyncLog).where(SyncLog.event == "clock_suspect")).scalar_one(),
        "duplicates_detected": db.execute(select(func.count()).select_from(SyncLog).where(SyncLog.event.in_(("duplicate_document", "duplicate_movement")))).scalar_one(),
        "last_sweep": capture.get_state(db, "sweep_last"), "last_ledger_check": capture.get_state(db, "ledger_check_last"),
        "maintenance_last_at": capture.get_state(db, "maintenance_last_at"), "last_integrity_check": json.loads(capture.get_state(db, "integrity_last") or "null"),
        "server_limits": json.loads(capture.get_state(db, "server_limits") or "null"),
        "policy_version": capture.get_state(db, "policy_version"), "snapshot": capture.get_state(db, "snapshot_done"),
        "numbering": numbering_block(db, info),
        "last_error": {"event": last_error.event, "detail": last_error.detail, "at": last_error.ts.isoformat()} if last_error else None,
    }


def _merge_block(db: Session):
    from app.sync import merge
    m = merge.current(db)
    return None if m is None else {"id": m.id, "state": m.state, "approved_by": m.approved_by, "held_events": merge.held_count(db)}


def numbering_block(db: Session, info) -> dict:
    """S5d: the device code, today's counter and the numbering format in use (the owner screen of S5e shows it)."""
    from datetime import date
    from app.core import numbering
    from app.models.sync import NumberingCounter
    from app.models.platform import Client
    code = info.device_code
    day = date.today().strftime("%Y%m%d")
    cid = db.execute(select(Client.id).order_by(Client.id).limit(1)).scalar_one_or_none()
    row = db.get(NumberingCounter, (cid, code, day)) if (code and cid) else None
    return {"enabled": numbering.enabled(), "device_code": code, "format": f"INV-{code}-YYYYMMDD-NNNN" if code else "INV-YYYYMMDD-NNNN (legacy until the device is registered)",
            "today_last_no": row.last_no if row else 0, "gap_mode": bool(capture.get_state(db, "numbering_gap"))}
