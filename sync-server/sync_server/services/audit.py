from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import AuditLog


def record(s: Session, now: datetime, tenant_id: str | None, actor: str, action: str, detail: dict | None = None) -> None:
    s.add(AuditLog(at=now, tenant_id=tenant_id, actor=actor[:64], action=action, detail=detail))
