from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import errors as E
from ..catalog import DEFAULT_POLICY, GROUPS, GROUP_TABLES
from ..models import SyncPolicy, Tenant
from . import audit


def effective(s: Session, tenant_id: str) -> dict[str, bool]:
    out = dict(DEFAULT_POLICY)
    for g, en in s.execute(select(SyncPolicy.entity_group, SyncPolicy.enabled).where(SyncPolicy.tenant_id == tenant_id)).all():
        if g in out:
            out[g] = bool(en)
    return out


def describe(s: Session, tenant_id: str) -> dict:
    t = s.get(Tenant, tenant_id)
    eff = effective(s, tenant_id)
    return {"policy_version": t.policy_version if t else 1,
            "entities": {g: {"enabled": eff[g], "category": GROUPS[g], "tables": GROUP_TABLES[g]} for g in GROUPS}}


def set_policy(s: Session, tenant: Tenant, categories: dict[str, bool], entities: dict[str, bool], actor: str, now: datetime) -> None:
    unknown = sorted(set(entities) - set(GROUPS)) + sorted(c for c in categories if c not in set(GROUPS.values()))
    if unknown:
        raise E.InvalidRequest("Unknown entity group or category.", details={"unknown": unknown, "entity_groups": sorted(GROUPS)})
    wanted: dict[str, bool] = {}
    for cat, en in categories.items():
        for g, c in GROUPS.items():
            if c == cat:
                wanted[g] = en
    wanted.update(entities)
    existing = {r.entity_group: r for r in s.execute(select(SyncPolicy).where(SyncPolicy.tenant_id == tenant.tenant_id)).scalars()}
    for g, en in wanted.items():
        row = existing.get(g)
        if row is None:
            s.add(SyncPolicy(tenant_id=tenant.tenant_id, entity_group=g, enabled=en, updated_at=now, updated_by=actor[:64]))
        else:
            row.enabled, row.updated_at, row.updated_by = en, now, actor[:64]
    tenant.policy_version += 1
    tenant.updated_at = now
    audit.record(s, now, tenant.tenant_id, actor, "policy_changed", {"entities": wanted})
