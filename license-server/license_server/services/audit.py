from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..models import AuditLog

# detail must never carry a licence key, a device secret, a password or a token
_FORBIDDEN = ("key", "secret", "password", "token", "signature")


def write(db: Session, now: datetime, *, actor_type: str, actor_id: str | None, action: str,
          entity_type: str | None = None, entity_id: str | None = None, detail: dict[str, Any] | None = None, ip: str | None = None) -> None:
    if detail:
        for k in detail:
            low = k.lower()
            if any(f in low for f in _FORBIDDEN) and low not in ("key_hint",):
                raise ValueError(f"audit detail field {k!r} could hold a secret")
    db.add(AuditLog(at=now, actor_type=actor_type, actor_id=actor_id, action=action,
                    entity_type=entity_type, entity_id=entity_id, detail=detail, ip=ip))
