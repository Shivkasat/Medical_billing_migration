"""Applying pulled events (S5c). Idempotent by event_uuid (sync_inbox) and by the sync uuid of every row / movement.

Rules (decisions D14):
* masters: upsert by sync_uuid, last writer wins by (updated_at, row_version); the losing side is recorded in sync_conflicts. A business key clash with ANOTHER uuid
  (branch code, customer mobile, doctor registration, manufacturer code, batch no) is the same real thing: both devices keep their own uuid and remember the other as
  an alias (symmetric, no coordination), so every later reference resolves on both sides.
* documents (ledger): inserted once; never merged. An invoice number that clashes is renamed `<no>~<device code>` (real numbering is S5d) and a conflict is recorded.
* stock: only movements travel. They are inserted by movement_uuid, then the three counters of the touched products are RECOMPUTED from the ledger (never copied).
* derived fields (sale profit / amount_paid / status, bill amount_paid / status) are recomputed here.
* an event that refers to a row that has not arrived yet stays `received` in the inbox and is retried; it never blocks the others.
Remote rows are written with session.info["sync_applying"] = True: no outbox event is created for them and row_version / updated_at are kept as they arrived.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.billing import round2
from app.core.purchase_bills import status_for
from app.models.branch import BranchStock
from app.models.business import Product, ProductBatch
from app.models.sync import InventoryMovement as M, SYNC_TABLES, SyncConflict, SyncInbox, Tombstone, display_of
from app.sync import capture
from app.sync import schema as S

KNOWN_VERSIONS = {1, 2, 3}           # newer unknown events remain parked, never dropped
CLOCK_LIMIT_SECONDS = 24 * 3600      # |occurred_at - server received_at| beyond this = the sending clock is suspect (R3): flagged, and time alone never decides
DOC_VOID_REASON = "deleted on another device"

NAME_KEYS = {"products": ("name", "barcode"), "suppliers": ("agency_name", "gst_number")}
UNIQUE_KEYS = {"branches": ("code",), "customers": ("mobile",), "doctors": ("registration_no",), "manufacturers": ("code",), "product_batches": ("product_id", "branch_id", "batch_no")}


class Missing(Exception):
    """A row this event refers to has not arrived yet."""

    def __init__(self, table: str, u):
        super().__init__(f"waiting for {table} {u}")


class Upgrade(Exception):
    """The event has a schema version this build does not know yet."""


class Bad(Exception):
    """The event can never be applied (unknown type, malformed payload)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _same(a, b) -> bool:
    """Equality that does not trip over Decimal / float / naive-vs-aware datetimes (SQLite returns naive values)."""
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, datetime) or isinstance(b, datetime):
        try:
            fix = lambda d: d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            return fix(a) == fix(b)
        except Exception:
            return False
    try:
        return float(a) == float(b) if not isinstance(a, (str, bool)) and not isinstance(b, (str, bool)) else a == b
    except Exception:
        return a == b


def _u(v) -> uuid.UUID | None:
    return None if v is None else uuid.UUID(str(v))


class Applier:
    def __init__(self, db: Session, client_id: int):
        self.db, self.cid = db, client_id
        self.alias: dict[str, str] = json.loads(capture.get_state(db, "alias", "{}") or "{}")      # "table:remote_uuid" -> local uuid
        self.alias_dirty = False
        self.touched_products: set[int] = set()
        self._rows: dict[tuple, object] = {}                       # (table, uuid) -> ORM row, for one apply_pending call (the identity map keeps them valid)
        self.src_device: uuid.UUID | None = None
        self.src_code: str = "X"
        self.suspect: bool = False
        self.received_at: datetime | None = None                         # the server time of the event being applied (set per event)

    # ───────────────────────── lookups ─────────────────────────
    def get(self, table: str, u):
        u = _u(u)
        if u is None:
            return None
        hit = self._rows.get((table, u))
        if hit is not None:
            return hit
        cls = S.model_for(table)
        inc = {"include_voided": True}
        row = self.db.execute(select(cls).where(cls.client_id == self.cid, cls.sync_uuid == u), execution_options=inc).scalar_one_or_none()
        if row is None:
            a = self.alias.get(f"{table}:{u}")
            if a:
                row = self.db.execute(select(cls).where(cls.client_id == self.cid, cls.sync_uuid == uuid.UUID(a)), execution_options=inc).scalar_one_or_none()
        if row is not None:
            self._rows[(table, u)] = row
        return row

    def need(self, table: str, u):
        if u is None:
            return None
        row = self.get(table, u)
        if row is None:
            raise Missing(table, u)
        return row

    def conflict(self, entity_type: str, entity_uuid, field: str | None, local, remote, resolution: str) -> None:
        record = SyncConflict(client_id=self.cid, entity_type=entity_type, entity_uuid=_u(entity_uuid), field=field, local_value=None if local is None else str(local)[:500],
                              remote_value=None if remote is None else str(remote)[:500], resolution=resolution)
        self.db.add(record)
        if field == 'document' and getattr(self, 'current_event_uuid', None):
            self.db.flush()
            capture.set_state(self.db, f'doc_review:{self.cid}:{record.id}', str(self.current_event_uuid))

    # ───────────────────────── rows ─────────────────────────
    def values(self, table: str, d: dict, *, skip_fk: str | None = None) -> dict:
        out = {}
        for c in S.columns_for(table, skip_fk=skip_fk):
            tgt = S.fk_target(c)
            key = S.uuid_key(c.name) if tgt else c.name
            if key not in d:
                continue
            if tgt:
                row = self.need(tgt, d[key])
                out[c.name] = None if row is None else row.id
            else:
                out[c.name] = S.from_json_value(c, d[key])
        return out

    def business_key_match(self, table: str, vals: dict):
        if table in NAME_KEYS:                                          # S5d: product = name + barcode, supplier = agency name + GST number (case and spaces ignored)
            return self._name_match(table, vals)
        keys = UNIQUE_KEYS.get(table)
        if not keys or any(vals.get(k) in (None, "") and k != "branch_id" for k in keys):
            return None
        cls = S.model_for(table)
        q = select(cls).where(cls.client_id == self.cid)
        for k in keys:
            q = q.where(getattr(cls, k) == vals.get(k)) if vals.get(k) is not None else q.where(getattr(cls, k).is_(None))
        return self.db.execute(q.limit(1)).scalar_one_or_none()

    def _name_match(self, table: str, vals: dict):
        namecol, second = NAME_KEYS[table]
        name = " ".join(str(vals.get(namecol) or "").split()).lower()
        if not name:
            return None
        cls = S.model_for(table)
        want = " ".join(str(vals.get(second) or "").split()).lower()
        for row in self.db.execute(select(cls).where(cls.client_id == self.cid, func.lower(getattr(cls, namecol)) == name)).scalars():
            have = " ".join(str(getattr(row, second) or "").split()).lower()
            if have == want:
                return row
        return None

    # ───────────────────────── masters ─────────────────────────
    def upsert_master(self, table: str, d: dict, p: dict | None = None) -> str:
        remote_uuid = _u(d["sync_uuid"])
        cls = S.model_for(table)
        vals = self.values(table, d)
        row = self.get(table, remote_uuid)
        if row is None:
            tomb = self.db.execute(select(Tombstone).where(Tombstone.client_id == self.cid, Tombstone.entity_type == table, Tombstone.entity_uuid == remote_uuid)).scalars().first()
            if tomb is not None and (p or {}).get("base_version") is not None and not self.suspect:
                # S5d: a REAL edit (schema 2, made without seeing the delete) is valid data: the row comes back with the edited values, the delete stays on record, so
                # that every device ends with the same row (the owner can delete it again). A schema-1 upsert never resurrects (S5c rule).
                self.db.delete(tomb)
                self.conflict(table, remote_uuid, None, "deleted here", "edited on another device without seeing the delete: the row is back with the edited values", "edit_after_delete")
                tomb = None
            elif tomb is not None:
                self.conflict(table, remote_uuid, None, "deleted here", "edited on another device after / without seeing the delete", "edit_after_delete")
                return "conflict"                                        # deleted here (or earlier): a late schema-1 upsert must not resurrect it, and the edit is on record
            twin = self.business_key_match(table, vals)
            if twin is not None and twin.sync_uuid != remote_uuid:       # the same real thing created on two devices
                self.alias[f"{table}:{remote_uuid}"] = str(twin.sync_uuid)
                self.alias_dirty = True
                self.conflict(table, twin.sync_uuid, "|".join(UNIQUE_KEYS.get(table) or NAME_KEYS[table]), str(twin.sync_uuid), str(remote_uuid), "identity_merged")
                row = twin
            else:
                if table == "branches":
                    vals["is_default"] = False if self.db.execute(select(func.count()).select_from(cls).where(cls.client_id == self.cid, cls.is_default.is_(True))).scalar_one() else vals.get("is_default", False)
                obj = cls(client_id=self.cid, sync_uuid=remote_uuid, **vals)
                self.db.add(obj)
                self.db.flush()
                self._rows[(table, remote_uuid)] = obj
                if table == "product_batches":
                    obj.qty_remaining = 0
                return "applied"
        # existing row
        p = p or {}
        if p.get("base_version") is not None:                            # schema 2: merge by base version, field by field
            return self._merge_v2(table, row, vals, p)
        def aware(d):
            return None if d is None else (d if d.tzinfo else d.replace(tzinfo=timezone.utc))      # SQLite returns naive values
        r_ver, r_at = int(vals.get("row_version") or 1), aware(vals.get("updated_at"))
        l_ver, l_at = int(getattr(row, "row_version", 1) or 1), aware(getattr(row, "updated_at", None))
        diffs = [(k, getattr(row, k), v) for k, v in vals.items() if k not in ("row_version", "updated_at", "created_at") and not _same(getattr(row, k), v)]
        if self.suspect:                                                 # a v1 update from a clock that is far off: time alone never decides (already flagged `clock_suspect`)
            return "conflict" if diffs else "applied"
        remote_newer = (r_at, r_ver) > (l_at, l_ver) if (r_at and l_at) else r_ver > l_ver
        if self._local_stamp_suspect(l_at):
            remote_newer = True                                          # S5f-B3
        if remote_newer:
            if table == "branches":
                vals.pop("is_default", None)
            for k, v in vals.items():
                setattr(row, k, v)
        elif diffs:
            for k, lv, rv in diffs[:5]:
                self.conflict(table, row.sync_uuid, k, lv, rv, "local_kept")
            return "conflict"
        return "applied"

    def _merge_v2(self, table: str, row, vals: dict, p: dict) -> str:
        """Schema 2 (R3, D16 A): the edit says which row_version it started from (`base_version`), which fields it changed (`changed`) and their old values (`base`).
        Per changed field: equal here -> nothing; here still equal to the old value -> take the new one; otherwise a REAL conflict: the local value stays, both are recorded.
        Without the old value of a field the edit is only taken when the local version still equals its base. Never overwrites valid local data."""
        base = p["base_version"]
        if isinstance(base, bool) or not isinstance(base, (int, str)) or not str(base).isdecimal() or int(base) < 1:
            raise ValueError("Invalid sync base_version; expected a positive integer.")
        if not isinstance(p.get("changed"), list) or not all(isinstance(key, str) for key in p["changed"]):
            raise ValueError("Invalid sync changed fields.")
        if not isinstance(p.get("base") or {}, dict):
            raise ValueError("Invalid sync base values.")
        base_ver, l_ver, r_ver = int(base), int(getattr(row, "row_version", 1) or 1), int(vals.get("row_version") or 1)
        changed, base_wire = set(p.get("changed") or []), p.get("base") or {}
        applied = conflicts = 0
        for c in S.columns_for(table):
            name = c.name
            tgt = S.fk_target(c)
            key = S.uuid_key(name) if tgt else name
            if name not in vals or name in ("row_version", "updated_at", "created_at") or key not in changed:
                continue
            if table == "branches" and name == "is_default":
                continue
            local, remote = getattr(row, name), vals[name]
            if _same(local, remote):
                continue
            if not tgt and key in base_wire:
                take = _same(local, S.from_json_value(c, base_wire[key]))
            else:
                take = base_ver == l_ver
            if take:
                setattr(row, name, remote)
                applied += 1
            elif self._remote_newer(row, vals):
                # a REAL conflict on the same field: both values are recorded for the owner, and the shop row follows the NEWER edit so that every device ends with the
                # same value (a skewed clock - flagged `clock_suspect` - never wins). Without this the devices would keep their own value for ever.
                self.conflict(table, row.sync_uuid, name, local, remote, "base_conflict_remote_newer")
                setattr(row, name, remote)
                conflicts += 1
            else:
                self.conflict(table, row.sync_uuid, name, local, remote, "base_conflict")
                conflicts += 1
        diverged = base_ver != l_ver
        row.row_version = max(l_ver, r_ver) + (1 if diverged else 0)       # a merged / conflicting row is a NEW local state: a later delete or edit built on the old version is checked again
        if applied and not diverged and vals.get("updated_at"):
            row.updated_at = vals["updated_at"]
        return "conflict" if conflicts else "applied"

    def _remote_newer(self, row, vals: dict) -> bool:
        if self.suspect:
            return False
        def aware(d):
            return None if d is None else (d if d.tzinfo else d.replace(tzinfo=timezone.utc))
        r_at, l_at = aware(vals.get("updated_at")), aware(getattr(row, "updated_at", None))
        if self._local_stamp_suspect(l_at):
            return True                                                 # S5f-B3 (D16-E): see _local_stamp_suspect
        return bool(r_at and l_at and r_at > l_at)

    def _local_stamp_suspect(self, l_at) -> bool:
        """The MIRROR of `self.suspect`. The device that receives a skewed edit keeps its own value (the event is flagged). The device whose own clock is far ahead must not do the same: its
        local stamp is more than 24 h after the server time at which the incoming (real) event was received, so it is just as untrustworthy and must not win on time. Only the future side:
        a local stamp far in the PAST simply loses. Both sides then pick the same (real) value. (If BOTH stamps are suspect the time cannot decide; see OPEN_ISSUES.)"""
        return bool(self.received_at and l_at and (l_at - self.received_at).total_seconds() > CLOCK_LIMIT_SECONDS)

    def delete_master(self, table: str, d: dict) -> str:
        u = _u(d["sync_uuid"])
        row = self.get(table, u)
        if row is None:
            if not self.db.execute(select(Tombstone.id).where(Tombstone.client_id == self.cid, Tombstone.entity_type == table, Tombstone.entity_uuid == u)).first():
                self.db.add(Tombstone(client_id=self.cid, entity_type=table, entity_uuid=u, device_id=self.src_device, reason="remote"))
            return "applied"
        if d.get("base_version") is not None and int(getattr(row, "row_version", 1) or 1) > int(d["base_version"]):
            self.conflict(table, u, None, f"edited here after version {d['base_version']} (now {row.row_version})", "deleted on another device", "delete_vs_edit")
            return "conflict"                                            # the local edit is valid data: the row stays, the clash is on record for the owner
        rid = row.id
        self._rows.pop((table, u), None)
        try:
            with self.db.begin_nested():
                self.db.delete(row)
                self.db.flush()
        except IntegrityError:
            self.conflict(table, u, None, "row is still referenced here", "deleted on another device", "delete_blocked")
            return "conflict"
        self.db.add(Tombstone(client_id=self.cid, entity_type=table, entity_uuid=u, device_id=self.src_device, reason=f"id:{rid}"))
        return "applied"

    # ───────────────────────── movements and counters ─────────────────────────
    def movements(self, moves: list[dict], occurred_at: datetime, snapshot_ev: bool = False) -> None:
        moves = moves or []
        known = set(self.db.execute(select(M.movement_uuid).where(M.movement_uuid.in_([_u(m["movement_uuid"]) for m in moves]))).scalars()) if moves else set()
        for m in moves:
            mu = _u(m["movement_uuid"])
            if mu in known:
                if not snapshot_ev:
                    capture.log_event(self.db, "warning", "duplicate_movement", f"movement {mu} arrived again under another event; applied once")
                continue
            product = self.need("products", m["product_uuid"])
            batch = self.need("product_batches", m.get("batch_uuid")) if m.get("batch_uuid") else None
            branch = self.need("branches", m.get("branch_uuid")) if m.get("branch_uuid") else None
            self.db.add(M(movement_uuid=mu, client_id=self.cid, product_id=product.id, batch_id=batch.id if batch else None, branch_id=branch.id if branch else None,
                          qty_delta=int(m["qty_delta"]), reason=m["reason"], source_type=m.get("source_type"), source_uuid=_u(m.get("source_uuid")), device_id=self.src_device,
                          created_at=occurred_at))
            self.touched_products.add(product.id)

    def recompute_counters(self) -> None:
        """The three counters of every touched product = sums of the ledger (the ledger is the truth, D4)."""
        if not self.touched_products:
            return
        self.db.flush()
        ids = sorted(self.touched_products)
        by_product = dict(self.db.execute(select(M.product_id, func.sum(M.qty_delta)).where(M.client_id == self.cid, M.product_id.in_(ids)).group_by(M.product_id)).all())
        by_batch = dict(self.db.execute(select(M.batch_id, func.sum(M.qty_delta)).where(M.client_id == self.cid, M.product_id.in_(ids), M.batch_id.isnot(None)).group_by(M.batch_id)).all())
        by_branch = {(p, b): q for p, b, q in self.db.execute(select(M.product_id, M.branch_id, func.sum(M.qty_delta)).where(M.client_id == self.cid, M.product_id.in_(ids))
                                                              .group_by(M.product_id, M.branch_id)).all()}
        before = {pid: (q, u, n) for pid, q, u, n in self.db.execute(select(Product.id, Product.stock_qty, Product.sync_uuid, Product.name).where(Product.id.in_(ids))).all()}
        for pid in ids:
            self.db.execute(update(Product).where(Product.id == pid).values(stock_qty=int(by_product.get(pid) or 0)).execution_options(synchronize_session=False))
            old, new = int((before.get(pid) or (0, None, None))[0] or 0), int(by_product.get(pid) or 0)
            if new < 0 <= old:                                              # S5f-B2 (D4): a merge made this stock negative: keep it (never clamp) and TELL the owner, once per crossing
                _, puid, pname = before[pid]
                self.conflict("products", puid, "stock_qty", old, new, "negative_stock")
                capture.log_event(self.db, "warning", "negative_stock", f"{pname}: the stock is {new} after merging other devices' sales (it was {old}); check the physical stock")
        for bid in self.db.execute(select(ProductBatch.id).where(ProductBatch.client_id == self.cid, ProductBatch.product_id.in_(ids))).scalars().all():
            self.db.execute(update(ProductBatch).where(ProductBatch.id == bid).values(qty_remaining=int(by_batch.get(bid) or 0)).execution_options(synchronize_session=False))
        have = {(r.product_id, r.branch_id): r for r in self.db.execute(select(BranchStock).where(BranchStock.client_id == self.cid, BranchStock.product_id.in_(ids))).scalars()}
        for (pid, br), q in by_branch.items():
            if br is None:
                continue
            row = have.pop((pid, br), None)
            if row is None:
                self.db.add(BranchStock(client_id=self.cid, product_id=pid, branch_id=br, qty=int(q or 0)))
            else:
                self.db.execute(update(BranchStock).where(BranchStock.id == row.id).values(qty=int(q or 0)).execution_options(synchronize_session=False))
        for (pid, br), row in have.items():
            self.db.execute(update(BranchStock).where(BranchStock.id == row.id).values(qty=0).execution_options(synchronize_session=False))
        self.db.flush()
        for o in list(self.db.identity_map.values()):               # only the rows whose counters were just rewritten behind the ORM's back
            if isinstance(o, (Product, ProductBatch, BranchStock)):
                self.db.expire(o)

    # ───────────────────────── documents ─────────────────────────
    def _insert_row(self, table: str, d: dict, *, skip_fk: str | None = None, **extra):
        cls = S.model_for(table)
        vals = self.values(table, d, skip_fk=skip_fk)
        vals.update(extra)
        obj = cls(client_id=self.cid, sync_uuid=_u(d["sync_uuid"]), **vals)
        if hasattr(cls, "device_id"):
            obj.device_id = self.src_device
        self.db.add(obj)
        return obj

    def _suffix(self, device_id) -> str:
        return "~" + (device_id.hex[:4] if device_id else "0000")

    def _resolve_invoice_clash(self, cls, no: str, incoming_uuid, incoming_date, incoming_device) -> str:
        """Interim rule until the numbering of S5d (D15): an invoice number that was issued is NEVER changed on the device that issued it. If an incoming sale
        carries a number that already exists here for ANOTHER sale, the LOCAL row is left alone and the INCOMING copy is stored under `<no>~<4 hex of its device id>`
        (unique key only), with a conflict recorded (`duplicate_invoice_number`). Known limit: that copy shows the suffix on this device; the real fix (a separate display
        number + device-prefixed numbering that prevents the clash at issue time) is S5d."""
        clash = self.db.execute(select(cls.sync_uuid).where(cls.client_id == self.cid, cls.invoice_no == no, cls.sync_uuid != incoming_uuid),
                                execution_options={"include_voided": True}).scalars().first()
        if clash is None:
            return no
        new = no + self._suffix(incoming_device)
        self.conflict("sale", incoming_uuid, "invoice_no", no, new, "duplicate_invoice_number")
        return new

    def recompute_sale(self, sale, paid_at_sale: bool) -> None:
        from app.models.business import SaleItem, SalePayment
        items = self.db.execute(select(SaleItem).where(SaleItem.sale_id == sale.id)).scalars().all()
        rows_total, n_rows = self.db.execute(select(func.coalesce(func.sum(SalePayment.amount), 0), func.count()).where(SalePayment.sale_id == sale.id)).one()
        rows_total = float(rows_total or 0)
        cost = sum(float(i.purchase_price or 0) * int(i.quantity or 0) for i in items)
        sub = float(sale.subtotal or 0)
        # a sale: subtotal - cost - discount; a refund (negative subtotal, positive quantities, routers/refunds.py): -(refund_subtotal - cost - refund_discount)
        sale.profit = round2(sub - cost - float(sale.discount or 0)) if sub >= 0 else round2(sub + cost - float(sale.discount or 0))
        has_rows = n_rows > 0
        sale.amount_paid = round2(rows_total) if has_rows else (round2(sale.grand_total) if paid_at_sale else 0.0)
        gt = float(sale.grand_total or 0)
        sale.status = "paid" if (sale.amount_paid >= gt - 0.005) else ("partial" if sale.amount_paid > 0 else "due")

    def document_matches(self, table, row, payload):
        from app.sync.documents import digest, snapshot
        current = digest(snapshot(self.db, table, row.sync_uuid, self.cid), table)
        base = payload.get("base_document_hash")
        incoming = payload.get("document_hash")
        baseline = payload.get("base_document")
        if not isinstance(base, str) or len(base) != 64 or not isinstance(baseline, dict) or base != digest(baseline, table) or incoming != digest(payload, table):
            self.conflict(table, row.sync_uuid, "document", current, incoming, "document_baseline_required")
            return False
        # Resolve aliases into THIS database's UUID namespace. Independent shops'
        # default branch/product identities may have been merged by business key.
        def translated_row(table, data, skip_fk=None):
            result = dict(data)
            for col in S.columns_for(table, skip_fk=skip_fk):
                target = S.fk_target(col)
                key = S.uuid_key(col.name)
                if target and result.get(key) is not None:
                    related = self.need(target, result[key])
                    result[key] = str(related.sync_uuid)
            return result
        if table == 'purchases':
            translated = {'line': translated_row(table, baseline['line'])}
        else:
            header, children, ctable, fk = ("sale", "items", "sale_items", "sale_id") if table == "sales" else ("bill", "lines", "purchases", "bill_id")
            translated = {header: translated_row(table, baseline[header]), children: [translated_row(ctable, child, fk) for child in baseline.get(children, [])]}
        if digest(translated, table) != current:
            self.conflict(table, row.sync_uuid, "document", current, incoming, "document_edit_conflict")
            return False
        return True

    def apply_sale(self, p: dict, occurred_at: datetime, created: bool) -> str:
        from app.models.business import Sale, SaleItem, SalePayment
        d = p["sale"]
        existing = self.get("sales", d["sync_uuid"])
        if existing is None and not created:
            raise Missing('sales', d['sync_uuid'])  # a correction cannot recreate a deleted/missing invoice
        if existing is not None and not created and not self.document_matches("sales", existing, p):
            return "conflict"
        if existing is not None and created:
            if p.get("snapshot"):
                return "applied"                                         # a snapshot overlapping live history: the same document twice is expected
            self.conflict("sale", d["sync_uuid"], "sync_uuid", display_of(existing.invoice_no), "a second event for the same document", "duplicate_document")
            return "conflict"                                            # applied once; the repeat is a visible record, not a silent skip
        vals = self.values("sales", d)
        if existing is None:
            printed = d.get("display_invoice_no") or display_of(vals["invoice_no"])           # S5d: what was printed; the internal key may differ here (clash marker)
            vals["invoice_no"] = self._resolve_invoice_clash(Sale, vals["invoice_no"], _u(d["sync_uuid"]), vals.get("sale_date"), self.src_device)
            vals["display_invoice_no"] = printed
            sale = Sale(client_id=self.cid, sync_uuid=_u(d["sync_uuid"]), device_id=self.src_device, profit=0.0, amount_paid=0.0, status="due", **vals)
            self.db.add(sale)
            self.db.flush()
        else:
            sale = existing
            vals.pop("invoice_no", None)                                  # the internal key and the printed number of a bill are never changed by a correction (D15.8)
            vals.pop("display_invoice_no", None)
            if sale.voided_at is not None and vals.get("voided_at") is None:
                for k in ("voided_at", "voided_by_device", "void_reason"):
                    vals.pop(k, None)                                    # a void is sticky: a late correction never un-voids
            for k, v in vals.items():
                setattr(sale, k, v)
        self._children(sale, p, "sales", "sale_id", {"items": "sale_items", "payments": "sale_payments"}, fresh=existing is None)
        self.db.flush()
        self.recompute_sale(sale, bool(d.get("paid_at_sale")))
        self.movements(p.get("movements"), occurred_at, bool(p.get("snapshot")))
        return "applied"

    def _children(self, parent, p: dict, ptable: str, fk: str, mapping: dict, fresh: bool = False) -> None:
        """Insert the children of a document; for a correction also update the ones that exist and drop the ones that are gone."""
        for key, table in mapping.items():
            if key not in p:
                continue
            cls = S.model_for(table)
            have = {} if fresh else {r.sync_uuid: r for r in self.db.execute(select(cls).where(getattr(cls, fk) == parent.id, cls.client_id == self.cid).execution_options(include_voided=True)).scalars()}
            keep = set()
            for d in p[key]:
                u = _u(d["sync_uuid"])
                keep.add(u)
                if u in have:
                    values = self.values(table, d, skip_fk=fk)
                    if table in ('sale_payments', 'purchase_payments') and not (table == 'sale_payments' and (have[u].note or '') == 'Split payment'):
                        if any(not _same(getattr(have[u], k), v) for k, v in values.items()):
                            self.conflict(table, u, None, 'Existing collection kept', 'Correction carried different payment data', 'payment_preserved')
                        continue
                    for k, v in values.items():
                        setattr(have[u], k, v)
                else:
                    self._insert_row(table, d, skip_fk=fk, **{fk: parent.id})
            for u, r in have.items():
                if u not in keep:
                    if table in ("sale_payments", "purchase_payments") and not (table == "sale_payments" and (r.note or "") == "Split payment"):
                        self.conflict(table, u, None, "payment exists locally", "absent from document correction", "payment_preserved")
                        continue
                    self.db.delete(r)

    def void_row(self, row, occurred_at: datetime, reason: str | None) -> bool:
        """R7: a ledger document deleted on another device is VOIDED here (marker + reason + who), never physically deleted. Reports exclude it (capture._hide_voided)."""
        if row is None or row.voided_at is not None:
            return False
        row.voided_at, row.voided_by_device, row.void_reason = occurred_at, self.src_device, (reason or DOC_VOID_REASON)[:120]
        capture.log_event(self.db, "info", "document_voided", f"{row.__table__.name} {row.sync_uuid}: {row.void_reason}")
        return True

    def delete_doc(self, table: str, u, occurred_at: datetime, p: dict) -> str:
        row = self.get(table, u)
        self.void_row(row, occurred_at, p.get("void_reason"))
        self.movements(p.get("movements"), occurred_at)                  # the reversal movements of the delete travel with it: stock is right, the rows stay for audit
        return "applied"

    def apply_payment(self, p: dict, ptable: str, ctable: str, fk: str, key: str) -> str:
        parent = self.need(ptable, p[key])
        d = p["payment"]
        if self.get(ctable, d["sync_uuid"]) is None:
            self._insert_row(ctable, d, skip_fk=fk, **{fk: parent.id})
            self.db.flush()
        if ptable == "sales":
            self.recompute_sale(parent, self._paid_at_sale_flag(parent))
        else:
            self.recompute_bill(parent)
        return "applied"

    def _paid_at_sale_flag(self, sale) -> bool:
        return False                                                  # a bill that later got payment rows is summed from its rows

    def recompute_bill(self, bill) -> None:
        from app.models.business import PurchasePayment
        paid = self.db.execute(select(func.coalesce(func.sum(PurchasePayment.amount), 0)).where(PurchasePayment.bill_id == bill.id)).scalar_one()
        bill.amount_paid = round2(paid)
        bill.status = status_for(bill.total or 0, bill.amount_paid)

    def apply_bill(self, p: dict, occurred_at: datetime, created: bool) -> str:
        from app.models.business import PurchaseBill
        d = p["bill"]
        existing = self.get("purchase_bills", d["sync_uuid"])
        if existing is None and not created:
            raise Missing('purchase_bills', d['sync_uuid'])
        if existing is not None and not created and not self.document_matches("purchase_bills", existing, p):
            return "conflict"
        if existing is not None and created:
            if p.get("snapshot"):
                return "applied"
            self.conflict("purchase_bill", d["sync_uuid"], "sync_uuid", existing.bill_no if hasattr(existing, "bill_no") else None, "a second event for the same document", "duplicate_document")
            return "conflict"
        vals = self.values("purchase_bills", d)
        if existing is None:
            bill = PurchaseBill(client_id=self.cid, sync_uuid=_u(d["sync_uuid"]), device_id=self.src_device, amount_paid=0.0, status="due", **vals)
            self.db.add(bill)
        else:
            bill = existing
            if bill.voided_at is not None and vals.get("voided_at") is None:
                for k in ("voided_at", "voided_by_device", "void_reason"):
                    vals.pop(k, None)
            for k, v in vals.items():
                setattr(bill, k, v)
        self.db.flush()
        self._children(bill, p, "purchase_bills", "bill_id", {"lines": "purchases", "payments": "purchase_payments"}, fresh=existing is None)
        self.db.flush()
        self.recompute_bill(bill)
        self.movements(p.get("movements"), occurred_at)
        return "applied"

    def apply_simple(self, table: str, d: dict, occurred_at: datetime, moves, upsert: bool = False) -> str:
        row = self.get(table, d["sync_uuid"])
        if row is not None and not upsert:
            return "applied"
        if row is None:
            self._insert_row(table, d)
        else:
            vals = self.values(table, d)
            if getattr(row, "voided_at", None) is not None and vals.get("voided_at") is None:
                for k in ("voided_at", "voided_by_device", "void_reason"):
                    vals.pop(k, None)
            for k, v in vals.items():
                setattr(row, k, v)
        self.db.flush()
        self.movements(moves, occurred_at)
        return "applied"

    # ───────────────────────── shop settings (R15) ─────────────────────────
    def apply_setting(self, p: dict, occurred: datetime) -> str:
        from app.core.shop import SHOP_SETTING_KEYS
        from app.models.business import ShopSetting
        key = p.get("key")
        if key not in SHOP_SETTING_KEYS:
            capture.log_event(self.db, "warning", "setting_ignored", f"key {str(key)[:40]} is not on the allow-list")
            return "applied"
        value = None if p.get("value") is None else str(p["value"])
        try:
            remote_at = datetime.fromisoformat(str(p.get("changed_at") or occurred.isoformat()).replace("Z", "+00:00"))
        except ValueError:
            remote_at = occurred
        row = self.db.execute(select(ShopSetting).where(ShopSetting.client_id == self.cid, ShopSetting.key == key)).scalar_one_or_none()
        mark = f"setting_at:{key}"
        local_at_s = capture.get_state(self.db, mark)
        if row is None:
            self.db.add(ShopSetting(client_id=self.cid, key=key, value=value))
            capture.set_state(self.db, mark, remote_at.isoformat().replace("+00:00", "Z"))
            return "applied"
        if row.value == value:
            return "applied"
        ref = uuid.uuid5(capture.SETTING_NS, f"{self.cid}:{key}")
        if self.suspect:
            return "conflict"                                            # already flagged `clock_suspect`; time alone does not replace a local value
        local_at = datetime.fromisoformat(local_at_s.replace("Z", "+00:00")) if local_at_s else None
        if local_at is not None and local_at >= remote_at:
            self.conflict("shop_setting", ref, key, row.value, value, "local_kept")
            return "conflict"
        self.conflict("shop_setting", ref, key, row.value, value, "lww_local_replaced")   # the loser (the local value) is on record
        row.value = value
        capture.set_state(self.db, mark, remote_at.isoformat().replace("+00:00", "Z"))
        return "conflict"

    # ───────────────────────── dispatch ─────────────────────────
    def apply(self, ev: dict) -> str:
        """-> applied | conflict (applied, with a conflict recorded). Raises Missing (retry later) or Bad (never)."""
        t, p = ev["event_type"], ev.get("payload") or {}
        self.current_event_uuid = ev.get('event_uuid')
        occurred = datetime.fromisoformat(str(ev["occurred_at"]).replace("Z", "+00:00"))
        ver = max(int(ev.get("schema_version") or 1), int(p.get("v") or 1))
        if ver > max(KNOWN_VERSIONS):
            raise Upgrade(f"needs event schema version {ver}; this app understands up to {max(KNOWN_VERSIONS)}")
        self.suspect = False
        self.received_at = None
        if ev.get("received_at"):
            try:
                self.received_at = datetime.fromisoformat(str(ev["received_at"]).replace("Z", "+00:00"))
                if self.received_at.tzinfo is None:
                    self.received_at = self.received_at.replace(tzinfo=timezone.utc)
                skew = (occurred - self.received_at).total_seconds()
                self.suspect = abs(skew) > CLOCK_LIMIT_SECONDS
            except ValueError:
                pass
        if self.suspect and ev.get("entity_uuid"):
            self.conflict(ev.get("entity_type") or "event", ev["entity_uuid"], "occurred_at", ev.get("received_at"), ev["occurred_at"], "clock_suspect")
        if t in ("sale.created", "sale.refunded"):
            return self.apply_sale(p, occurred, True)
        if t == "sale.corrected":
            if p.get("deleted"):
                return self.delete_doc("sales", p["sync_uuid"], occurred, p)
            return self.apply_sale(p, occurred, False)
        if t == "sale.payment_added":
            return self.apply_payment(p, "sales", "sale_payments", "sale_id", "sale_uuid")
        if t == "purchase.bill_created":
            return self.apply_bill(p, occurred, True)
        if t == "purchase.corrected":
            if "line" in p:
                existing = self.get('purchases', p['line']['sync_uuid'])
                if existing is None:
                    raise Missing('purchases', p['line']['sync_uuid'])
                if existing is not None and not self.document_matches('purchases', existing, p):
                    return 'conflict'
                return self.apply_simple("purchases", p["line"], occurred, p.get("movements"), upsert=True)
            if p.get("deleted"):
                return self.delete_doc("purchase_bills", p["sync_uuid"], occurred, p)
            return self.apply_bill(p, occurred, False)
        if t == "purchase.payment_added":
            return self.apply_payment(p, "purchase_bills", "purchase_payments", "bill_id", "bill_uuid")
        if t == "purchase.line_created":
            return self.apply_simple("purchases", p["line"], occurred, p.get("movements"))
        if t == "purchase_return.created":
            return self.apply_simple("purchase_returns", p["row"], occurred, p.get("movements"))
        if t == "stock_transfer.created":
            return self.apply_simple("stock_transfers", p["row"], occurred, p.get("movements"))
        if t == "expense.created":
            return self.apply_simple("expenses", p["row"], occurred, p.get("movements"), upsert=bool(p.get("edit")))
        if t == "expense.voided":
            self.void_row(self.get("expenses", p["sync_uuid"]), occurred, p.get("void_reason"))
            return "applied"
        if t == "shop_setting.changed":
            return self.apply_setting(p, occurred)
        if t == "stock.adjusted":
            self.movements(p.get("movements"), occurred)
            return "applied"
        for table, prefix in S.MASTERS.items():
            if t == f"{prefix}.upserted":
                return self.upsert_master(table, p["row"], p)
            if t == f"{prefix}.deleted":
                return self.delete_master(table, p)
        raise Bad(f"unknown event type {t}")


# ───────────────────────── the inbox: store, apply, retry ─────────────────────────
def store_page(db: Session, client_id: int, events: list[dict]) -> int:
    """Durably remember every pulled event (idempotent by event_uuid) BEFORE applying anything. Returns how many were new."""
    new = 0
    have = set(db.execute(select(SyncInbox.event_uuid).where(SyncInbox.client_id == client_id, SyncInbox.event_uuid.in_([uuid.UUID(e["event_uuid"]) for e in events]))).scalars()) if events else set()
    for ev in events:
        u = uuid.UUID(ev["event_uuid"])
        if u in have:
            continue
        have.add(u)
        db.add(SyncInbox(client_id=client_id, event_uuid=u, source_device_id=_u(ev["device_id"]), event_type=ev["event_type"][:60], payload=json.dumps(ev, separators=(",", ":")),
                         status="received"))
        new += 1
    db.flush()
    return new


def _pending_pages(db: Session, client_id: int, page_size: int):
    """Visit later events even when an entire first page waits for dependencies."""
    cursor = 0
    upper = db.execute(select(func.max(SyncInbox.id)).where(SyncInbox.client_id == client_id)).scalar() or 0
    while cursor < upper:
        rows = db.execute(select(SyncInbox).where(
            SyncInbox.client_id == client_id, SyncInbox.status == "received",
            SyncInbox.id > cursor, SyncInbox.id <= upper,
        ).order_by(SyncInbox.id).limit(max(1, page_size))).scalars().all()
        if not rows:
            break
        cursor = rows[-1].id
        yield from rows


def apply_pending(db: Session, client_id: int, *, limit: int = 2000, max_passes: int = 6) -> dict:
    """Apply what is `received`, in server order, retrying events that wait for another row until a pass makes no progress. Each event runs in its own savepoint:
    a failure rolls back that event only."""
    counts = {"applied": 0, "conflict": 0, "pending": 0, "failed": 0}
    ap = Applier(db, client_id)
    db.info["sync_applying"] = True
    try:
        for _ in range(max_passes):
            rows = _pending_pages(db, client_id, limit)
            progress = 0
            counts["pending"] = 0
            for row in rows:
                ev = json.loads(row.payload)
                ap.src_device, ap.src_code = _u(ev["device_id"]), ev.get("device_code") or "X"
                try:
                    with db.begin_nested():
                        status = ap.apply(ev)
                    row.status, row.applied_at, row.error = ("conflict" if status == "conflict" else "applied"), _now(), None
                    counts[status] += 1
                    progress += 1
                except Upgrade as exc:                                      # D15.10: an unknown newer version is parked, visible, never dropped; it does not block the others
                    row.status, row.error = "wait_upgrade", str(exc)[:250]
                    capture.log_event(db, "warning", "event_waiting_upgrade", f"{row.event_type} {row.event_uuid}: {row.error}")
                    counts["wait_upgrade"] = counts.get("wait_upgrade", 0) + 1
                    progress += 1
                except Missing as exc:
                    row.error = str(exc)[:300]
                    counts["pending"] += 1
                except Exception as exc:                                    # one bad event never stops the others
                    row.status, row.error = "failed", f"{type(exc).__name__}: {str(exc)[:250]}"
                    capture.log_event(db, "error", "apply_failed", f"{row.event_type} {row.event_uuid}: {row.error}")
                    counts["failed"] += 1
                    progress += 1
            ap.recompute_counters()                 # once per pass for every product the pass touched (the ledger is the truth; cheaper than once per event)
            ap.touched_products = set()
            if not progress or not counts["pending"]:
                break
        if ap.alias_dirty:
            capture.set_state(db, "alias", json.dumps(ap.alias, sort_keys=True))
        db.flush()
        return counts
    finally:
        db.info.pop("sync_applying", None)


def release_waiting_upgrade(db: Session) -> int:
    """After the app was upgraded: events parked as `wait_upgrade` whose version is known now go back to `received` (apply_pending takes them in server order)."""
    n = 0
    for row in db.execute(select(SyncInbox).where(SyncInbox.status == "wait_upgrade")).scalars().all():
        ev = json.loads(row.payload)
        if max(int(ev.get("schema_version") or 1), int((ev.get("payload") or {}).get("v") or 1)) <= max(KNOWN_VERSIONS):
            row.status, row.error = "received", None
            n += 1
    db.flush()
    return n
