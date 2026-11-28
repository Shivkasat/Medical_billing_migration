"""Request / response models. Request models IGNORE unknown fields (extra="ignore"): a `tenant_id` in a body is never read, never stored and never an error,
because the tenant comes only from the verified token. Events are validated one by one (service layer) so one bad event does not fail the batch."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class In(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RegisterIn(In):
    device_id: uuid.UUID                       # device_info.device_id of the desktop
    label: str | None = Field(default=None, max_length=120)
    app_version: str | None = Field(default=None, max_length=40)
    pairing_code: str | None = Field(default=None, max_length=128)       # S5e (R18): only read when the store has set a pairing code; never stored or logged


class PairingIn(In):
    code: str = Field(max_length=128)


class HeartbeatIn(In):
    app_version: str | None = Field(default=None, max_length=40)
    pending_events: int | None = Field(default=None, ge=0, le=10**9)
    last_cursor: int | None = Field(default=None, ge=0)


class ConflictIn(In):
    conflict_uuid: uuid.UUID
    event_uuid: uuid.UUID | None = None
    entity_type: str = Field(min_length=1, max_length=40)
    entity_uuid: uuid.UUID | None = None
    field: str | None = Field(default=None, max_length=60)
    local_value: str | None = None
    remote_value: str | None = None
    detected_at: datetime
    resolved_at: datetime | None = None
    resolution: str | None = Field(default=None, max_length=30)


class ConflictsIn(In):
    conflicts: list[ConflictIn] = Field(min_length=1)


class StatusIn(In):
    status: str
    reason: str | None = Field(default=None, max_length=200)


class PolicyIn(In):
    entities: dict[str, bool] = Field(default_factory=dict)       # entity group -> enabled
    categories: dict[str, bool] = Field(default_factory=dict)     # "synced-ledger" / "synced-master" -> enabled (applied first, then `entities`)


def event_envelope_example() -> dict[str, Any]:
    return {"event_uuid": str(uuid.uuid4()), "device_id": str(uuid.uuid4()), "event_type": "sale.created", "entity_type": "sale",
            "entity_uuid": str(uuid.uuid4()), "schema_version": 1, "occurred_at": "2026-11-21T10:15:00Z", "payload": {}}
