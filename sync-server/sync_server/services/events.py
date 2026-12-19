"""Push and pull of the per-store event log (decision B: per-event results, one transaction per batch)."""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from .. import errors as E
from ..catalog import EVENT_SCHEMA_VERSIONS, EVENT_TYPE_RE, FORBIDDEN_KEYS, INTEGER_ID_KEYS, MOVEMENT_REASONS, classify
from ..config import Limits
from ..models import Device, Event, Tenant
from . import policy as policy_svc
from .auth import Principal

MAX_DEPTH = 24
MAX_MOVEMENTS = 2000


@dataclass
class _Ok:
    event_uuid: uuid.UUID
    row: dict[str, Any]
    group: str


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("not a uuid string")
    return uuid.UUID(value)


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("occurred_at must be an ISO 8601 string")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("occurred_at needs a UTC offset (use ...Z)")
    return dt.astimezone(timezone.utc)


def _scan(payload: Any) -> str | None:
    """None if clean, else the rejection code. Iterative (no recursion limit problems); refuses derived caches and absurd depth."""
    stack = [(payload, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > MAX_DEPTH:
            return "payload_too_deep"
        if isinstance(node, dict):
            for k, v in node.items():
                if k in FORBIDDEN_KEYS:
                    return "counter_value_forbidden"
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(node, list):
            for v in node:
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
    return None


def _check_movements(event_type: str, payload: dict) -> tuple[str, str] | None:
    moves = payload.get("movements")
    if moves is None:
        return ("invalid_movements", "stock.adjusted needs a non-empty movements list.") if event_type == "stock.adjusted" else None
    if not isinstance(moves, list) or (not moves and event_type == "stock.adjusted") or len(moves) > MAX_MOVEMENTS:
        return "invalid_movements", f"movements must be a list of 1..{MAX_MOVEMENTS} items."
    for m in moves:
        if not isinstance(m, dict):
            return "invalid_movements", "every movement must be an object."
        if INTEGER_ID_KEYS & m.keys():
            return "integer_id_forbidden", "movements identify rows by sync uuid (product_uuid, batch_uuid, branch_uuid), never by integer id."
        try:
            required = (_uuid_or_none(m.get("movement_uuid")), _uuid_or_none(m.get("product_uuid")))
            _uuid_or_none(m.get("batch_uuid"))
            _uuid_or_none(m.get("branch_uuid"))
            if None in required:
                raise ValueError
        except (ValueError, TypeError):
            return "invalid_movements", "movement_uuid and product_uuid are required uuids; batch_uuid / branch_uuid are uuids or null."
        q = m.get("qty_delta")
        if isinstance(q, bool) or not isinstance(q, int) or q == 0:
            return "invalid_movements", "qty_delta must be a non-zero integer."
        if m.get("reason") not in MOVEMENT_REASONS:
            return "invalid_movements", "reason must be one of " + ", ".join(MOVEMENT_REASONS) + "."
    return None


def _validate(raw: Any, principal: Principal, limits: Limits) -> _Ok | tuple[uuid.UUID | None, str, str]:
    """-> _Ok or (event_uuid, code, message)."""
    if not isinstance(raw, dict):
        return None, "invalid_event", "An event must be a JSON object."
    try:
        event_uuid = _uuid_or_none(raw.get("event_uuid"))
        if event_uuid is None:
            raise ValueError
    except (ValueError, TypeError):
        return None, "invalid_event", "event_uuid must be a uuid string."
    try:
        device_id = _uuid_or_none(raw.get("device_id"))
    except (ValueError, TypeError):
        return event_uuid, "invalid_event", "device_id must be a uuid string."
    if device_id != principal.device_id:
        return event_uuid, "device_mismatch", "device_id is not the registered id of the calling device."
    etype = raw.get("event_type")
    if not isinstance(etype, str) or len(etype) > 60 or not EVENT_TYPE_RE.match(etype):
        return event_uuid, "invalid_event", "event_type must look like 'sale.created'."
    cls = classify(etype)
    if isinstance(cls, str):
        return event_uuid, cls, ("This table is local-only or cloud-only and never syncs." if cls == "not_syncable" else "Unknown event type for this contract version.")
    group, category = cls
    version = raw.get("schema_version")
    if isinstance(version, bool) or version not in limits.schema_versions:
        return event_uuid, "unsupported_schema_version", f"Supported schema_version values: {list(limits.schema_versions)}."
    try:
        occurred = _parse_time(raw.get("occurred_at"))
    except (ValueError, TypeError):
        return event_uuid, "invalid_event", "occurred_at must be an ISO 8601 UTC time such as 2026-11-21T10:15:00Z."
    entity_type = raw.get("entity_type")
    if entity_type is not None and (not isinstance(entity_type, str) or not 0 < len(entity_type) <= 40):
        return event_uuid, "invalid_event", "entity_type must be a string of at most 40 characters or null."
    try:
        entity_uuid = _uuid_or_none(raw.get("entity_uuid"))
    except (ValueError, TypeError):
        return event_uuid, "invalid_event", "entity_uuid must be a uuid string or null."
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        return event_uuid, "invalid_event", "payload must be a JSON object."
    canon_payload = _canon(payload)
    size = len(canon_payload.encode("utf-8"))
    if size > limits.max_event_bytes:
        return event_uuid, "event_too_large", f"The payload is {size} bytes; the limit is {limits.max_event_bytes}."
    bad = _scan(payload)
    if bad:
        return event_uuid, bad, ("Derived caches (stock counters, paid amount, profit) never travel: stock goes as movements, money as payments." if bad == "counter_value_forbidden"
                                 else "The payload is nested too deeply.")
    mv = _check_movements(etype, payload)
    if mv:
        return event_uuid, mv[0], mv[1]
    digest = hashlib.sha256((_canon([etype, entity_type, str(entity_uuid) if entity_uuid else None, str(device_id), occurred.isoformat(), version]) + "\n" + canon_payload).encode("utf-8")).hexdigest()
    row = {"event_uuid": event_uuid, "device_id": device_id, "event_type": etype, "entity_group": group, "category": category, "entity_type": entity_type,
           "entity_uuid": entity_uuid, "schema_version": version, "occurred_at": occurred, "payload": payload, "payload_hash": digest, "size_bytes": size}
    return _Ok(event_uuid, row, group)


def push(s: Session, p: Principal, raw_events: list[Any], limits: Limits) -> dict:
    """One batch. Returns {"results": [...same order as the request...], "accepted", "duplicates", "rejected", "last_seq"}.

    The tenant row is locked FOR UPDATE until the commit: no other push of this store can interleave, so (a) the seq numbers are contiguous and issued in commit
    order, (b) the existence check below cannot race with another insert of the same event_uuid. A rejected event costs no seq number."""
    # populate_existing: authentication already loaded this row WITHOUT the lock; after waiting for the lock the counters must be re-read, not taken from the session
    tenant = s.execute(select(Tenant).where(Tenant.tenant_id == p.tenant_id).with_for_update().execution_options(populate_existing=True)).scalar_one()
    eff = policy_svc.effective(s, p.tenant_id)
    checked = [_validate(raw, p, limits) for raw in raw_events]
    uuids = [c.event_uuid for c in checked if isinstance(c, _Ok)]
    existing: dict[uuid.UUID, str] = {}
    if uuids:
        existing = {u: h for u, h in s.execute(select(Event.event_uuid, Event.payload_hash).where(Event.tenant_id == p.tenant_id, Event.event_uuid.in_(uuids))).all()}
    results: list[dict] = []
    new_rows: list[dict] = []
    seen_in_batch: dict[uuid.UUID, str] = {}
    seq = tenant.last_seq
    accepted = duplicates = rejected = 0
    for c in checked:
        if not isinstance(c, _Ok):
            u, code, msg = c
            results.append({"event_uuid": str(u) if u else None, "status": "rejected", "code": code, "message": msg})
            rejected += 1
            continue
        h = c.row["payload_hash"]
        known = existing.get(c.event_uuid, seen_in_batch.get(c.event_uuid))
        if known is not None:
            if known == h:
                results.append({"event_uuid": str(c.event_uuid), "status": "duplicate"})
                duplicates += 1
            else:       # the same event id with other content is an ERROR, never a silent skip
                results.append({"event_uuid": str(c.event_uuid), "status": "rejected", "code": "event_uuid_reused",
                                "message": "This event_uuid was already accepted with different content."})
                rejected += 1
            continue
        if not eff.get(c.group, False):
            results.append({"event_uuid": str(c.event_uuid), "status": "rejected", "code": "category_disabled",
                            "message": f"Sync of '{c.group}' is switched off for this store.", "details": {"entity_group": c.group}})
            rejected += 1
            continue
        seq += 1
        seen_in_batch[c.event_uuid] = h
        new_rows.append({**c.row, "tenant_id": p.tenant_id, "seq": seq, "device_code": p.device.device_code, "received_at": p.now})
        res = {"event_uuid": str(c.event_uuid), "status": "accepted", "seq": seq}
        skew = (c.row["occurred_at"] - p.now).total_seconds()
        if abs(skew) > limits.clock_skew_flag_seconds:               # S5d (R3): accepted, never dropped, but the device (and the receivers) can see its clock is far off
            res["clock_skew_seconds"] = int(skew)
        results.append(res)
        accepted += 1
    if new_rows:
        s.execute(insert(Event), new_rows)
        tenant.last_seq = seq
        tenant.updated_at = p.now
    dev = s.get(Device, (p.tenant_id, p.licence_device_id))
    dev.last_push_at = dev.last_seen_at = p.now
    dev.events_pushed = int(dev.events_pushed or 0) + len(new_rows)
    return {"results": results, "accepted": accepted, "duplicates": duplicates, "rejected": rejected, "last_seq": tenant.last_seq}


def pull(s: Session, p: Principal, after: int, limit: int, max_page: int, include_own: bool) -> dict:
    """Events with seq > after, oldest first. No lock: `last_seq` is read first; everything <= it is committed (see models.py), so the page can never skip."""
    last = s.execute(select(Tenant.last_seq).where(Tenant.tenant_id == p.tenant_id)).scalar_one()
    if after > last:
        raise _cursor_ahead(last)
    limit = max(1, min(limit, max_page))
    q = select(Event).where(Event.tenant_id == p.tenant_id, Event.seq > after, Event.seq <= last)
    if not include_own:
        q = q.where(Event.device_id != p.device_id)
    rows = s.execute(q.order_by(Event.seq).limit(limit)).scalars().all()
    if len(rows) == limit:
        cursor = rows[-1].seq
        more = cursor < last
    else:
        cursor, more = last, False                   # scanned to the end of what was committed when we looked (also skips a tail of own events)
    dev = s.get(Device, (p.tenant_id, p.licence_device_id))
    dev.last_seen_at = p.now
    events, used = [], 0
    budget = 4 * 1024 * 1024
    for r in rows:
        event = {"seq": r.seq, "event_uuid": str(r.event_uuid), "device_id": str(r.device_id), "device_code": r.device_code,
                 "event_type": r.event_type, "entity_type": r.entity_type, "entity_uuid": str(r.entity_uuid) if r.entity_uuid else None,
                 "schema_version": r.schema_version, "occurred_at": r.occurred_at.isoformat().replace("+00:00", "Z"),
                 "received_at": r.received_at.isoformat().replace("+00:00", "Z"), "payload": r.payload}
        size = len(json.dumps(event, ensure_ascii=True, separators=(",", ":")).encode("utf-8")) + 1
        if events and used + size > budget:
            cursor, more = events[-1]["seq"], True
            break
        events.append(event)
        used += size
    return {"events": events, "next_cursor": cursor, "has_more": more, "last_seq": last}



class CursorAhead(E.ApiError):
    status = 409
    code = "cursor_ahead"
    message = "The cursor is ahead of this store's log. Start again from 0 (the server may have been restored)."


def _cursor_ahead(last: int) -> CursorAhead:
    return CursorAhead(details={"last_seq": last})
