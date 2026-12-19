"""Baselines for whole-document correction. Payments stay independent facts.

Conflict payloads remain in SyncInbox for review; a refused correction must not
partially replace children or post its stock movements.
"""
import hashlib
import json
from decimal import Decimal

from sqlalchemy import select

from app.sync import schema as S

SKIP = {"row_version", "updated_at", "edit_token", "paid_at_sale", "invoice_no", "display_invoice_no"}


def _normal(value):
    if isinstance(value, dict):
        return {k: _normal(v) for k, v in value.items() if k not in SKIP}
    if isinstance(value, list):
        return sorted((_normal(v) for v in value), key=lambda v: str(v.get("sync_uuid", "")) if isinstance(v, dict) else str(v))
    if isinstance(value, (float, Decimal)):
        return str(Decimal(str(value)).normalize())
    return value


def digest(payload, table):
    if table == 'purchases':
        return hashlib.sha256(json.dumps(_normal(payload.get('line')), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    header, children = ("sale", "items") if table == "sales" else ("bill", "lines")
    body = {header: payload.get(header), children: payload.get(children) or []}
    return hashlib.sha256(json.dumps(_normal(body), sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def snapshot(db, table, sync_uuid, client_id):
    """Read database state before pending ORM edits are flushed."""
    conn = db.connection()
    parent = S.model_for(table).__table__
    row = conn.execute(select(parent).where(parent.c.sync_uuid == sync_uuid, parent.c.client_id == client_id)).mappings().first()
    if row is None:
        return None

    def wire(table, row, skip_fk=None):
        out = {"sync_uuid": str(row["sync_uuid"])}
        for col in S.columns_for(table, skip_fk=skip_fk):
            target = S.fk_target(col)
            value = row[col.name]
            if target in S.SYNC_TABLES:
                target_table = S.model_for(target).__table__
                uid = conn.execute(select(target_table.c.sync_uuid).where(target_table.c.id == value, target_table.c.client_id == client_id)).scalar() if value is not None else None
                out[S.uuid_key(col.name)] = str(uid) if uid is not None else None
            else:
                out[col.name] = S.to_json_value(value)
        return out

    if table == 'purchases':
        return {'line': wire(table, row)}

    header, children, child_table, fk = ("sale", "items", "sale_items", "sale_id") if table == "sales" else ("bill", "lines", "purchases", "bill_id")
    child = S.model_for(child_table).__table__
    rows = conn.execute(select(child).where(child.c[fk] == row["id"], child.c.client_id == client_id)).mappings()
    return {header: wire(table, row), children: [wire(child_table, item, fk) for item in rows]}
