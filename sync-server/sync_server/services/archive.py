"""Retention hook (S5d). The rule is: 5 years online, then ARCHIVED (moved to cold storage), never permanently deleted. The archival JOB is a later step; this
module is the read-only hook it will use. Nothing here writes or deletes, and no route in this server deletes events (tests/test_s5d_server.py proves it)."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Event


def candidates(s: Session, tenant_id: str, now: datetime, years: int = 5) -> dict:
    cutoff = now - timedelta(days=365 * years)
    n, lo, hi, size = s.execute(select(func.count(), func.min(Event.seq), func.max(Event.seq), func.coalesce(func.sum(Event.size_bytes), 0))
                                .where(Event.tenant_id == tenant_id, Event.occurred_at < cutoff)).one()
    return {"cutoff": cutoff.isoformat().replace("+00:00", "Z"), "events": int(n), "first_seq": lo, "last_seq": hi, "bytes": int(size), "action": "none (report only; archival never deletes)"}
