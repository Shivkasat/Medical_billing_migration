"""S5f simulator helpers (tests only; never imported by the product).

A scripted world = ONE real sync server (the sync-server project) + 2 or 3 desktop databases (SQLite, or real PostgreSQL 16 when SYNC_TEST_PG_BIN is set and the
tests run as a non-root user) + the real agent on each desktop. Business writes go through the same ORM / the same route code as the product, so the outbox
hooks and the stock ledger run for real.

`check_all(...)` is the contract every scenario ends with (the five assertions of the S5f prompt):
  1. every device holds the same canonical data;
  2. the ledger sum equals the counters on every device (products, batches, branch stock), checked by an INDEPENDENT query and by consistency.ledger_check;
  3. no unpushed and no unapplied events;
  4. the server holds every event exactly once and exactly the events the devices wrote;
  5. ops.integrity_check says `match` on every device.
Each call appends one row to RESULTS (printed as the SCENARIO TABLE at the end of the run; written as JSON when S5F_EVIDENCE is set).
"""
from __future__ import annotations

import json
import os
import time
import uuid
from types import SimpleNamespace

from sqlalchemy import func, select

from tests import sync_pg_harness
from tests.sync_harness import Desk, TENANT, sync_both

RESULTS: list[dict] = []


# ───────────────────────────── world ─────────────────────────────
def backend_name(pgx) -> str:
    return "postgresql16" if pgx is not None else "sqlite"


def make_world(rig, tmp_path, pgx, monkeypatch, n: int = 2, *, seed: bool = True):
    """A (first device, with data made BEFORE sync existed) + n-1 empty joiners, all `live` and in step. Returns the list of desks (A, B[, C])."""
    from tests.test_sync_s5d_onboarding import make_first, onboard
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    desks = [a]
    for name in "BCDE"[: n - 1]:
        d = rig.mk(name)
        assert onboard(d, tmp_path, pgx).run() == "live", name
        desks.append(d)
    sync_both(*desks, rounds=3)
    return desks


def offline(*desks):
    for d in desks:
        d.transport.down = True


def online(*desks):
    for d in desks:
        d.transport.down = False


def settle(*desks, rounds: int = 4):
    sync_both(*desks, rounds=rounds)


# ───────────────────────────── reading ─────────────────────────────
def server_event_uuids(rig) -> list:
    from sync_server.models import Event
    with rig.engine.connect() as c:
        return list(c.execute(select(Event.event_uuid)).scalars().all())


def server_events_of(rig, tenant: str) -> list:
    from sync_server.models import Event
    with rig.engine.connect() as c:
        return list(c.execute(select(Event.event_uuid).where(Event.tenant_id == tenant)).scalars().all())


def canon(d: Desk) -> dict:
    """The canonical picture of one device (no integer ids, nothing device specific): Desk.state() plus masters that state() does not cover."""
    from app.models.branch import Branch
    from app.models.business import Customer, Product
    st = d.state()
    from app.core import branch_stock as bs
    from app.models.business import ProductBatch
    with d.sf() as db:
        st["customers"] = {c.mobile: (c.name, c.address, c.notes) for c in db.query(Customer).all()}
        prods = {p.id: p for p in db.query(Product).all()}
        key = lambda p: f"{p.name}|{p.barcode or ''}"                                   # two products may share a name (different barcodes): never key by name alone
        st["products"] = {key(p): (p.stock_qty, float(p.selling_price), float(p.purchase_price)) for p in prods.values()}
        st["batches"] = {(key(prods[b.product_id]), b.batch_no): (b.qty_received, b.qty_remaining) for b in db.query(ProductBatch).all()}
        st["branch_stock"] = {(key(prods[r.product_id]), db.get(Branch, r.branch_id).code): r.qty for r in db.query(bs.BranchStock).all() if r.qty}
        st["product_attrs"] = {key(p): (p.category, p.selling_price and float(p.selling_price)) for p in prods.values()}
        st["branches"] = sorted(b.code for b in db.query(Branch).all())
    return st


def ledger_vs_counters(d: Desk) -> dict:
    """An INDEPENDENT recomputation (plain SQL sums) of every counter from the ledger. -> {} when they agree, else {what: (counter, ledger)}."""
    from app.core import branch_stock as bs
    from app.models.business import Product, ProductBatch
    from app.models.sync import InventoryMovement as M
    bad: dict = {}
    with d.sf() as db:
        by_p = dict(db.execute(select(M.product_id, func.sum(M.qty_delta)).group_by(M.product_id)).all())
        by_b = dict(db.execute(select(M.batch_id, func.sum(M.qty_delta)).where(M.batch_id.isnot(None)).group_by(M.batch_id)).all())
        by_s = {(p, b): q for p, b, q in db.execute(select(M.product_id, M.branch_id, func.sum(M.qty_delta)).where(M.branch_id.isnot(None)).group_by(M.product_id, M.branch_id)).all()}
        for p in db.query(Product).all():
            if int(p.stock_qty or 0) != int(by_p.get(p.id) or 0):
                bad[f"product {p.name}"] = (int(p.stock_qty or 0), int(by_p.get(p.id) or 0))
        for b in db.query(ProductBatch).all():
            if int(b.qty_remaining or 0) != int(by_b.get(b.id) or 0):
                bad[f"batch {b.batch_no}"] = (int(b.qty_remaining or 0), int(by_b.get(b.id) or 0))
        seen = set()
        for r in db.query(bs.BranchStock).all():
            seen.add((r.product_id, r.branch_id))
            if int(r.qty or 0) != int(by_s.get((r.product_id, r.branch_id)) or 0):
                bad[f"branch_stock {r.product_id}/{r.branch_id}"] = (int(r.qty or 0), int(by_s.get((r.product_id, r.branch_id)) or 0))
        for k, q in by_s.items():
            if k not in seen and int(q or 0) != 0:
                bad[f"branch_stock {k} (no counter row)"] = (0, int(q))
    return bad


def printed_numbers(d: Desk) -> list[str]:
    from app.models.business import Sale
    with d.sf() as db:
        return sorted(s.display_invoice_no or s.invoice_no for s in db.query(Sale).all())


def stock(d: Desk, name: str) -> int:
    return d.product(name)["stock"]


def conflicts_of(d: Desk, resolution: str | None = None) -> list:
    return d.conflicts(resolution)


# ───────────────────────────── the contract ─────────────────────────────
def check_all(rig, desks, scenario: str, *, pgx=None, started: float | None = None, note: str = "", tenant: str | None = None) -> dict:
    from app.models.sync import SyncInbox, SyncOutbox
    from app.sync import consistency as CS, ops
    t0 = time.time()
    settle(*desks, rounds=4)
    base = canon(desks[0])
    for d in desks[1:]:
        c = canon(d)
        diff = sorted(k for k in set(base) | set(c) if base.get(k) != c.get(k))
        assert not diff, f"{scenario}: {desks[0].name} and {d.name} hold different data in {diff}"
    for d in desks:
        bad = ledger_vs_counters(d)                                          # first: it names WHICH counter differs
        assert not bad, f"{scenario}: ledger sum != counters on {d.name}: {bad}"
        assert canon(d)["integrity"] is True, f"{scenario}: ledger sum != counters on {d.name} (the device's own integrity flag is false)"
        with d.sf() as db:
            assert CS.ledger_check(db, d.cid)["mismatches"] == 0, f"{scenario}: ledger_check on {d.name}"
            assert db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).count() == 0, f"{scenario}: unpushed events on {d.name}"
            assert db.query(SyncInbox).filter(SyncInbox.status.notin_(("applied", "conflict"))).count() == 0, f"{scenario}: unapplied events on {d.name}"
    ev = server_events_of(rig, tenant) if tenant else server_event_uuids(rig)
    assert len(ev) == len(set(ev)), f"{scenario}: the server holds an event twice"
    written = []
    for d in desks:
        with d.sf() as db:
            written += [str(o.event_uuid) for o in db.query(SyncOutbox)]
    assert {str(u) for u in ev} == set(written), f"{scenario}: server log != what the devices wrote (server-only {len({str(u) for u in ev} - set(written))}, device-only {len(set(written) - {str(u) for u in ev})})"
    assert len(written) == len(set(written)), f"{scenario}: a device wrote the same event id twice"
    verdicts = {}
    for d in desks:
        r = ops.integrity_check(d.agent)
        verdicts[d.name] = r["state"]
        assert r["state"] == "match", f"{scenario}: integrity on {d.name}: {json.dumps(r)[:1500]}"
    row = {"scenario": scenario, "backend": backend_name(pgx), "devices": len(desks), "server_events": len(ev), "integrity": verdicts, "check_seconds": round(time.time() - t0, 2), "note": note}
    if started is not None:
        row["scenario_seconds"] = round(time.time() - started, 2)
    RESULTS.append(row)
    return row


def print_table(title: str = "S5f SCENARIO TABLE") -> str:
    lines = [f"\n{title}", "%-62s %-13s %4s %8s  %s" % ("scenario", "backend", "dev", "events", "integrity")]
    for r in RESULTS:
        lines.append("%-62s %-13s %4d %8d  %s" % (r["scenario"][:62], r["backend"], r["devices"], r["server_events"], ",".join(f"{k}:{v}" for k, v in r["integrity"].items())))
    out = "\n".join(lines)
    print(out)
    path = os.environ.get("S5F_EVIDENCE")
    if path:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        old = []
        if os.path.exists(path):
            try:
                old = json.loads(open(path, encoding="utf-8").read())
            except Exception:
                old = []
        keep = [o for o in old if (o["scenario"], o["backend"]) not in {(r["scenario"], r["backend"]) for r in RESULTS}]
        open(path, "w", encoding="utf-8").write(json.dumps(keep + RESULTS, indent=1))
    return out


# ───────────────────────────── a refund through the REAL route ─────────────────────────────
def refund(d: Desk, sale_id: int, qty: int | None = None, reason: str = "Customer Return") -> dict:
    """POST /api/sales/{id}/refund, called as a function with the real route code (same numbering, stock, batch, audit). The owner is the caller."""
    from starlette.requests import Request
    from app.core.tenancy import TenantScope
    from app.models.business import SaleItem
    from app.models.tenant import TenantUser
    from app.routers import refunds as R
    scope = {"type": "http", "method": "POST", "path": f"/api/sales/{sale_id}/refund", "headers": [], "client": ("127.0.0.1", 1), "query_string": b"", "server": ("test", 80)}
    with d.sf() as db:
        user = db.query(TenantUser).filter_by(client_id=d.cid).first()
        from app.models.platform import Client
        client = db.get(Client, d.cid)
        ctx = SimpleNamespace(user=user, client=client, session={})
        items = db.query(SaleItem).filter_by(sale_id=sale_id).all()
        body = {"items": [{"sale_item_id": i.id, "quantity": qty if qty is not None else i.quantity} for i in items], "reason": reason}
        return R.refund_sale(sale_id, Request(scope), body, ctx, TenantScope(db, d.cid), db)


def sale_id_by_printed(d: Desk, printed: str) -> int:
    from app.models.business import Sale
    with d.sf() as db:
        s = db.query(Sale).filter((Sale.display_invoice_no == printed) | (Sale.invoice_no == printed)).one()
        return s.id


# ───────────────────────────── a device clock that is wrong ─────────────────────────────
import contextlib  # noqa: E402
import datetime as _dt  # noqa: E402

_CLOCK_MODULES = ("app.core.ledger", "app.models.sync", "app.models.business", "app.core.billing", "app.sync.apply", "app.sync.capture", "app.sync.merge", "app.sync.ops", "app.sync.agent", "tests.sync_harness")


@contextlib.contextmanager
def clock(delta: _dt.timedelta):
    """Everything this PROCESS asks the wall clock while the block runs is `delta` ahead (negative = behind): business timestamps, outbox `occurred_at`, row stamps, invoice-number dates,
    the agent's `now`. Use it around the work of ONE device; the other devices and the sync server (real time) are outside the block."""
    import importlib
    real = _dt.datetime

    class Skewed(real):
        @classmethod
        def now(cls, tz=None):
            return real.now(tz) + delta

        @classmethod
        def utcnow(cls):
            return real.utcnow() + delta

    import sys
    for name in _CLOCK_MODULES:
        importlib.import_module(name)
    saved = []
    names = list(_CLOCK_MODULES) + [n for n in list(sys.modules) if n.startswith("app.models.")]      # EVERY model module: row stamps (updated_at) come from each module's own _now()
    for name in dict.fromkeys(names):
        m = sys.modules.get(name)
        if m is not None and getattr(m, "datetime", None) is real:
            saved.append((m, m.datetime))
            m.datetime = Skewed
    try:
        yield
    finally:
        for m, old in saved:
            m.datetime = old
