"""S5a: migration 0025 on REAL PostgreSQL with realistic data volume.

    MEDVERSE_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m scripts.lan_load.migration_volume --products 50000 --sales 100000 [--json out.json]

Steps: scratch cluster, migrate to head, load data (Core inserts, so no ledger hooks), downgrade to 0024 (also proves the downgrade on real data),
upgrade to 0025 TIMED, then verify: every synced row has a distinct sync_uuid, the ledger reproduces all three counters (app.core.ledger.integrity),
a second reconcile inserts nothing, downgrade + upgrade once more works, `alembic check` finds no drift between models and migrations.
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, func, insert, select, text
from sqlalchemy.orm import Session

from app.desktop import migrate as mg
from app.desktop import pg_manager
from app.desktop.pg_manager import PgSettings, PostgresManager

CH = 10000
LOCK_TIMEOUT_MS = 120_000           # a statement that waits for a lock longer than this FAILS (names the lock) instead of hanging for ever
FORBIDDEN_PORTS = {5432, 54329}     # a normal PostgreSQL and the port of the real Medverse database: never used for the scratch cluster


class Progress:
    """Prints which stage is running, with the time since the start, flushed at once (visible live, also from pytest with capsys.disabled())."""

    def __init__(self, total: int, emit=None):
        self.total, self.n, self.t0 = total, 0, time.monotonic()
        self.emit = emit or (lambda line: print(line, file=sys.stderr, flush=True))

    def stage(self, text: str) -> None:
        self.n += 1
        self.emit(f"[migration-volume {time.strftime('%H:%M:%S')} +{time.monotonic() - self.t0:6.1f}s] stage {self.n}/{self.total}: {text}")

    def note(self, text: str) -> None:
        self.emit(f"[migration-volume {time.strftime('%H:%M:%S')} +{time.monotonic() - self.t0:6.1f}s]   {text}")


def default_deadline(products: int, sales: int) -> float:
    """Whole-run safety net in seconds (env MEDVERSE_TEST_DEADLINE overrides). It does not make anything wait longer: when it passes, the scratch
    server is stopped, so whatever is blocked fails with an error and the run ends instead of hanging."""
    env = (os.environ.get("MEDVERSE_TEST_DEADLINE") or "").strip()
    return float(env) if env else 600.0 + (products + sales) / 40.0


def _with_lock_timeout(url: str) -> str:
    return url + ("&" if "?" in url else "?") + f"options=-c%20lock_timeout%3D{LOCK_TIMEOUT_MS}"


def _kill_postmaster(mgr: PostgresManager) -> None:
    pid = pg_manager.read_pid_file_pid(mgr.s.pid_file)
    if not pid:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=30)
        else:
            os.kill(pid, signal.SIGKILL)
    except Exception:
        pass


def shutdown_cluster(mgr: PostgresManager, say=None) -> bool:
    """Stop the scratch server whatever happened: pg_ctl immediate first, then (if it still answers) kill the postmaster. Only this cluster's own data folder is touched.
    Returns True when the server is down."""
    for attempt in ("pg_ctl stop -m immediate", "kill postmaster"):
        try:
            if attempt.startswith("pg_ctl"):
                mgr.stop(mode="immediate", timeout=30)
            else:
                _kill_postmaster(mgr)
                time.sleep(1.0)
            if not mgr.status().running:
                if say:
                    say(f"scratch PostgreSQL on port {mgr.s.port} is stopped ({attempt})")
                return True
        except Exception as exc:
            if say:
                say(f"{attempt} did not work: {str(exc)[:150]}")
    return False


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def load(engine, cid: int, branch: int, products: int, sales: int, items_per_sale: int = 3, customers: int = 0):
    from app.models.branch import BranchStock
    from app.models.business import Customer, Product, ProductBatch, Sale, SaleItem
    from app.models.business import Supplier, Expense

    def bulk(table, rows):
        for i in range(0, len(rows), CH):
            with engine.begin() as c:
                c.execute(insert(table), rows[i:i + CH])

    bulk(Product.__table__, [{"client_id": cid, "name": f"Product {i}", "selling_price": 10, "purchase_price": 5, "stock_qty": 20 + i % 50} for i in range(products)])
    pids = [r[0] for r in engine.connect().execute(select(Product.id).where(Product.client_id == cid).order_by(Product.id))]
    qty = {pid: 20 + i % 50 for i, pid in enumerate(pids)}
    bulk(ProductBatch.__table__, [{"client_id": cid, "product_id": pid, "batch_no": f"B{pid}", "expiry_date": date(2028, 1, 1), "qty_received": qty[pid], "qty_remaining": qty[pid] // 2,
                                   "branch_id": branch} for pid in pids])
    bulk(BranchStock.__table__, [{"client_id": cid, "product_id": pid, "branch_id": branch, "qty": qty[pid]} for pid in pids])
    bulk(Customer.__table__, [{"client_id": cid, "name": f"Cust {i}", "mobile": f"9{i:09d}"} for i in range(customers or products // 2)])
    bulk(Supplier.__table__, [{"client_id": cid, "agency_name": f"Agency {i}"} for i in range(max(10, products // 50))])
    bulk(Expense.__table__, [{"client_id": cid, "expense_date": date.today(), "category": "rent", "amount": 100.0} for _ in range(max(10, sales // 20))])
    bulk(Sale.__table__, [{"client_id": cid, "invoice_no": f"INV-{i}"} for i in range(sales)])
    sids = [r[0] for r in engine.connect().execute(select(Sale.id).where(Sale.client_id == cid).order_by(Sale.id))]
    items = []
    for n, sid in enumerate(sids):
        for k in range(items_per_sale):
            items.append({"client_id": cid, "sale_id": sid, "product_id": pids[(n + k) % len(pids)], "product_name": "x", "quantity": 1, "unit_price": 10.0, "total_price": 10.0})
    bulk(SaleItem.__table__, items)
    return {"products": products, "batches": products, "branch_stock": products, "sales": sales, "sale_items": len(items)}


def run(products=2000, sales=4000, items_per_sale=3, workdir: Path | None = None, pg_bin: str | None = None,
        progress=None, deadline_seconds: float | None = None) -> dict:
    pg_bin = pg_bin or os.environ["MEDVERSE_TEST_PG_BIN"]
    home = Path(workdir or tempfile.mkdtemp(prefix="medverse_mig_")) / "home"
    port = _free_port()
    while port in FORBIDDEN_PORTS:
        port = _free_port()
    env = {"MEDVERSE_HOME": str(home), "MEDVERSE_PG_BIN": pg_bin, "MEDVERSE_PG_PORT": str(port)}
    mgr = PostgresManager(PgSettings.from_environment(env))
    out: dict = {}
    P = Progress(12, progress)
    eng = None
    done = threading.Event()
    deadline = deadline_seconds if deadline_seconds is not None else default_deadline(products, sales)

    def _watchdog():
        if not done.wait(deadline):
            P.note(f"DEADLINE of {deadline:.0f}s passed: stopping the scratch PostgreSQL so the blocked step fails instead of hanging (stage {P.n}/{P.total})")
            shutdown_cluster(mgr, P.note)

    threading.Thread(target=_watchdog, name="migration-volume-watchdog", daemon=True).start()
    _at_exit = lambda: shutdown_cluster(mgr)                      # noqa: E731  (also when the interpreter ends in an unusual way)
    atexit.register(_at_exit)
    try:
        # the scratch cluster must live inside the work folder, never in a real Medverse / PostgreSQL folder
        if home.resolve() not in mgr.s.pgdata.resolve().parents:
            raise RuntimeError(f"refusing to run: {mgr.s.pgdata} is not inside the scratch folder {home}")
        P.stage(f"start a scratch PostgreSQL (port {port}, data folder {mgr.s.pgdata}); your own databases are not touched")
        mgr.ensure_running()
        url = _with_lock_timeout(mgr.database_url())
        cfg = mg.alembic_config(url)
        P.stage("migrate the empty scratch database to head")
        command.upgrade(cfg, "head")
        eng = create_engine(url)
        adm = mgr.connect("postgres", role="admin", autocommit=True)       # the superuser may read data_directory, the app role may not
        try:
            with adm.cursor() as cur:
                cur.execute("SELECT inet_server_port(), current_setting('data_directory')")
                where = cur.fetchone()
        finally:
            adm.close()
        out["isolation"] = {"port": where[0], "data_directory": where[1], "inside_scratch_folder": Path(where[1]).resolve() == mgr.s.pgdata.resolve()}
        P.note(f"connected to the scratch server: port {where[0]}, data folder {where[1]}")
        P.stage("create the volume shop (plan, owner, default branch)")
        from app.core.provisioning import create_client_with_owner, default_trial_expiry
        from app.models.platform import SubscriptionPlan
        from app.models.tenant import Permission
        from app.models.branch import Branch
        with Session(eng) as db:
            Permission.seed_defaults(db)
            plan = SubscriptionPlan(name="Plan", price_monthly=100, max_users=50, max_products=500000, max_bills_per_month=10 ** 7, cloud_backup=True, advanced_reports=True,
                                    barcode_module=True, multi_user=True)
            db.add(plan); db.commit()
            c = create_client_with_owner(db, shop_name="Volume Shop", owner_name="Owner", mobile="9990000000", email=None, address=None, gst_number=None, plan_id=plan.id,
                                         subscription_expiry=default_trial_expiry(), username="owner", password="correct-horse-battery", is_trial=False,
                                         created_by_type="super_admin", created_by_id=1)
            cid = c.id
            branch = db.query(Branch).filter_by(client_id=cid, is_default=True).one().id
        P.stage(f"load {products} products, {sales} sales ({sales * items_per_sale} sale items) with bulk inserts")
        t = time.monotonic(); out["rows"] = load(eng, cid, branch, products, sales, items_per_sale); out["load_seconds"] = round(time.monotonic() - t, 1)
        P.note(f"loaded in {time.monotonic() - t:.1f}s")
        P.stage("downgrade to 0024 (proves the downgrade on real data)")
        t = time.monotonic(); command.downgrade(cfg, "0024"); out["downgrade_seconds"] = round(time.monotonic() - t, 1)
        P.stage("upgrade to 0025 (TIMED: sync_uuid backfill, unique indexes, opening ledger)")
        t = time.monotonic(); command.upgrade(cfg, "0025"); out["upgrade_seconds"] = round(time.monotonic() - t, 1)
        P.note(f"upgrade took {out['upgrade_seconds']}s")
        P.stage("check sync_uuid is filled and distinct in every synced table, and the ledger sum equals the stock")
        with eng.connect() as c2:
            out["tables_with_sync_uuid"] = {}
            from app.models import sync as s
            for tname in s.SYNC_TABLES:
                n, d = c2.execute(text(f'SELECT count(*), count(DISTINCT sync_uuid) FROM "{tname}"')).one()
                nulls = c2.execute(text(f'SELECT count(*) FROM "{tname}" WHERE sync_uuid IS NULL')).scalar()
                out["tables_with_sync_uuid"][tname] = {"rows": n, "distinct": d, "nulls": nulls}
            out["movements"] = c2.execute(text("SELECT count(*), COALESCE(sum(qty_delta),0) FROM inventory_movements")).one()._asdict() if False else dict(zip(("rows", "sum"), c2.execute(text("SELECT count(*), COALESCE(sum(qty_delta),0) FROM inventory_movements")).one()))
            out["stock_total"] = c2.execute(text("SELECT COALESCE(sum(stock_qty),0) FROM products")).scalar()
        P.stage("ledger integrity (products / batches / branches) and idempotent second reconcile")
        from app.core import ledger
        with Session(eng) as db:
            t = time.monotonic(); integ = ledger.integrity(db, cid); out["integrity_seconds"] = round(time.monotonic() - t, 1)
            out["integrity"] = {"ok": integ["ok"], "checked": integ["checked"], "mismatches": len(integ["products"]) + len(integ["batches"]) + len(integ["branches"])}
            out["second_reconcile_inserts"] = sum(ledger.reconcile_opening(db.connection(), cid).values())
            db.commit()
        out["unique_sync_uuids_everywhere"] = all(v["rows"] == v["distinct"] and v["nulls"] == 0 for v in out["tables_with_sync_uuid"].values())
        P.stage("downgrade + upgrade once more")
        t = time.monotonic(); command.downgrade(cfg, "0024"); command.upgrade(cfg, "0025"); out["down_up_again_seconds"] = round(time.monotonic() - t, 1)
        P.stage("alembic check (models and migrations agree on real PostgreSQL)")
        command.upgrade(cfg, "head")                               # S5d: the models carry the 0026 / 0027 columns, so the drift check is made at head
        command.check(mg.alembic_config(url))                  # models and migrations agree
        out["alembic_check"] = "no drift"
        P.stage("collect server version and database size")
        with eng.connect() as c3:
            out["pg_version"] = c3.execute(text("SHOW server_version")).scalar()
            out["db_size_mb"] = round(c3.execute(text("SELECT pg_database_size(current_database())")).scalar() / 1e6, 1)
        P.note("all stages finished")
    except BaseException as exc:
        P.note(f"FAILED in stage {P.n}/{P.total}: {type(exc).__name__}: {str(exc)[:300]}")
        raise
    finally:
        done.set()
        if eng is not None:
            eng.dispose()
        P.stage("stop the scratch PostgreSQL")
        if not shutdown_cluster(mgr, P.note):
            P.note(f"WARNING: could not stop the scratch PostgreSQL; stop it by hand: pg_ctl stop -D \"{mgr.s.pgdata}\" -m immediate")
        else:
            atexit.unregister(_at_exit)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--products", type=int, default=2000)
    ap.add_argument("--sales", type=int, default=4000)
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    res = run(a.products, a.sales)
    print(json.dumps(res, indent=2, default=str))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, default=str))
    ok = res["integrity"]["ok"] and res["unique_sync_uuids_everywhere"] and res["second_reconcile_inserts"] == 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
