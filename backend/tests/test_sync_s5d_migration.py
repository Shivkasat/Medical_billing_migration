"""S5d-11: migrations 0026 (display number + counters) and 0027 (void markers + merge table): backup -> restore into a copy -> dry run -> downgrade -> upgrade again,
exact invoice strings before / after, the trigger that keeps a printed number immutable, `alembic check` (no drift). SQLite always; real PostgreSQL when
SYNC_TEST_PG_BIN is set and the tests do not run as root."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import MetaData, Table, create_engine, insert, text
from uuid import uuid4

import app.models  # noqa: F401
from app.database import Base
from app.desktop import migrate as mg
from scripts.migration_rehearsal import rehearse
from tests import sync_pg_harness

PRINTED = ["INV-20261101-0001", "INV-20261101-0001~ab12", "INV-20261102-0007", "REF-20261102-0008", "INV-A-20261103-0001", "LEGACY/7~", "X~12", "INV-9~zzzz"]
EXPECT_DISPLAY = {"INV-20261101-0001": "INV-20261101-0001", "INV-20261101-0001~ab12": "INV-20261101-0001", "INV-20261102-0007": "INV-20261102-0007", "REF-20261102-0008": "REF-20261102-0008",
                  "INV-A-20261103-0001": "INV-A-20261103-0001", "LEGACY/7~": "LEGACY/7~", "X~12": "X~12", "INV-9~zzzz": "INV-9~zzzz"}     # only a real 4-hex marker is removed


@pytest.fixture(scope="module")
def pg_cluster(tmp_path_factory):
    ok, why = sync_pg_harness.can_run()
    if not ok:
        pytest.skip(why)
    pg = sync_pg_harness.ScratchPg(tmp_path_factory.mktemp("migpg"), deadline_s=1500).start()
    yield pg
    pg.stop()


def seed_0025(engine, extra_sales: int = 0):
    """A database at 0025 with a shop and sales whose keys are the strings above (+ n plain ones). Core inserts: the models have columns this old schema does not."""
    from app.models.business import Product, Sale, SaleItem
    from app.models.platform import Client, SubscriptionPlan
    with engine.begin() as c:
        c.execute(insert(SubscriptionPlan.__table__), [{"name": "Plan", "price_monthly": 1, "max_users": 5, "max_products": 100, "max_bills_per_month": 100,
                                                        "cloud_backup": True, "advanced_reports": True, "barcode_module": True, "multi_user": True}])
        plan_id = c.execute(text("SELECT id FROM subscription_plans")).scalar()
        c.execute(insert(Client.__table__), [{"client_code": "CL-MIG0001", "shop_name": "Mig Shop", "owner_name": "O", "mobile": "9990000001", "plan_id": plan_id,
                                              "subscription_expiry": date(2030, 1, 1)}])
        cid = c.execute(text("SELECT id FROM clients")).scalar()
        c.execute(insert(Product.__table__), [{"client_id": cid, "name": "P", "selling_price": 10, "purchase_price": 5, "stock_qty": 5}])
        # Seed the historical schema, not today's Sale defaults (which include
        # gst_by_item from 0032). Reflection keeps this an actual 0025 fixture.
        old_sales = Table("sales", MetaData(), autoload_with=c)
        def row(no, total):
            identity = uuid4()
            return {"client_id": cid, "invoice_no": no, "grand_total": total,
                    "sale_date": datetime.now(timezone.utc),
                    "sync_uuid": identity if c.dialect.name == "postgresql" else identity.hex}
        c.execute(insert(old_sales), [row(no, 10.0) for no in PRINTED] +
                  [row(f"INV-20261110-{i:04d}", 1.0) for i in range(extra_sales)])
    return cid


def cfg_for(url):
    return mg.alembic_config(url)


def at_0025(url):
    cfg = cfg_for(url)
    command.upgrade(cfg, "0025")
    return cfg


def check_exact(eng):
    with eng.connect() as c:
        rows = dict(c.execute(text("SELECT invoice_no, display_invoice_no FROM sales WHERE invoice_no NOT LIKE 'INV-20261110-%'")).all())
        trig = None
        try:
            c.execute(text("UPDATE sales SET display_invoice_no = 'CHANGED' WHERE invoice_no = 'INV-20261102-0007'"))
            trig = "allowed"
        except Exception as exc:
            trig = "refused: " + str(exc).splitlines()[0][:90]
    return {"display": rows, "trigger": trig}


def run_case(url, pg_bin=None, workdir=None, sales=0):
    eng = create_engine(url)
    seed = at_0025(url)
    seed_0025(eng, sales)
    eng.dispose()
    return rehearse(url, from_rev="0025", to_rev="0027", pg_bin=pg_bin, workdir=workdir, extra_checks=check_exact)


def assert_report(r):
    assert r["ok"], {k: v for k, v in r.items() if k.startswith(("copy", "restore", "downgrade", "invoice", "reupgrade"))}
    assert r["restore_equals_source"] and r["invoice_keys_unchanged_by_upgrade"] and r["downgrade_restores_state"] and r["reupgrade_equals_first_upgrade"]
    assert r["extra"]["display"] == EXPECT_DISPLAY                                      # the exact strings
    assert r["extra"]["trigger"].startswith("refused") and "immutable" in r["extra"]["trigger"]
    assert set(r["copy_before"]["invoice_keys"]) >= set(PRINTED)                       # keys identical before and after


def test_0026_0027_rehearsal_on_sqlite_with_exact_strings_trigger_and_downgrade(tmp_path):
    url = f"sqlite:///{tmp_path / 'src.db'}"
    r = run_case(url, workdir=tmp_path / "w")
    assert_report(r)
    print("S5d-11 sqlite timings:", {k: v for k, v in r.items() if k.endswith("_seconds")})


def test_null_to_value_is_allowed_by_the_trigger_so_the_sweep_can_fill_a_row_written_outside_the_orm(tmp_path):
    url = f"sqlite:///{tmp_path / 'a.db'}"
    command.upgrade(cfg_for(url), "0027")
    eng = create_engine(url)
    seed_cols = seed_0025.__globals__
    from app.models.platform import Client
    with eng.begin() as c:
        c.execute(text("INSERT INTO subscription_plans (name, price_monthly, max_users, max_products, max_bills_per_month, cloud_backup, advanced_reports, barcode_module, multi_user) "
                       "VALUES ('P',1,1,1,1,1,1,1,1)"))
        c.execute(text("INSERT INTO clients (client_code, shop_name, owner_name, mobile, plan_id, subscription_expiry, status) VALUES ('CL-X','S','O','9','1','2030-01-01','active')"))
        c.execute(text("INSERT INTO sales (client_id, invoice_no, grand_total, sync_uuid) VALUES (1,'RAW-1',1,'00000000000000000000000000000001')"))
    with eng.begin() as c:
        c.execute(text("UPDATE sales SET display_invoice_no = 'RAW-1' WHERE invoice_no = 'RAW-1'"))                    # NULL -> value: allowed
    with pytest.raises(Exception, match="immutable"):
        with eng.begin() as c:
            c.execute(text("UPDATE sales SET display_invoice_no = 'RAW-2' WHERE invoice_no = 'RAW-1'"))               # value -> other value: refused
    with eng.connect() as c:
        assert c.execute(text("SELECT display_invoice_no FROM sales")).scalar() == "RAW-1"


def test_models_and_migrations_agree_at_head_on_sqlite(tmp_path):
    url = f"sqlite:///{tmp_path / 'h.db'}"
    command.upgrade(cfg_for(url), "head")
    eng = create_engine(url)
    with eng.connect() as c:
        diffs = compare_metadata(MigrationContext.configure(c), Base.metadata)
    assert diffs == [], diffs


def test_the_restore_of_the_backup_is_a_complete_rollback(tmp_path):
    """Rollback plan 2 (instead of a downgrade): throw the migrated database away and use the backup. The copy of the backup equals the source in every key."""
    url = f"sqlite:///{tmp_path / 'src.db'}"
    r = run_case(url, workdir=tmp_path / "w", sales=50)
    assert r["restore_equals_source"] and r["copy_before"]["counts"]["sales"] == 58 and r["downgrade_restores_state"]


def test_0026_0027_rehearsal_on_real_postgresql_with_pg_dump_backup_and_restore(pg_cluster, tmp_path):
    pg = pg_cluster
    name = "mig_" + tmp_path.name[-8:].replace("-", "_").lower()
    pg.admin(f'CREATE DATABASE "{name}"')
    url = pg.url(name)
    r = run_case(url, pg_bin=str(pg.bin), workdir=tmp_path / "w", sales=2000)
    assert_report(r)
    assert r["dialect"] == "postgresql" and r["backup_seconds"] >= 0
    ev = os.environ.get("S5D_EVIDENCE_DIR")                                                # timings are evidence, not part of the repo
    if ev:
        (Path(ev) / "migration_0026_0027_rehearsal_small_pg.json").write_text(json.dumps(
            {k: v for k, v in r.items() if k.endswith("_seconds") or k in ("dialect", "ok", "from", "to")} | {"sales_rows": r["copy_before"]["counts"]["sales"]}, indent=2))
    print("S5d-11 PostgreSQL timings:", {k: v for k, v in r.items() if k.endswith("_seconds")})


def test_alembic_check_finds_no_drift_on_real_postgresql_at_head(pg_cluster):
    pg = pg_cluster
    pg.admin('CREATE DATABASE "mig_check"')
    url = pg.url("mig_check")
    cfg = cfg_for(url)
    command.upgrade(cfg, "head")
    command.check(cfg)


@pytest.mark.skipif(not os.environ.get("S5D_MIG_ROWS"), reason="set S5D_MIG_ROWS=300000 for the migration volume rehearsal")
def test_0026_0027_rehearsal_volume_on_real_postgresql(pg_cluster, tmp_path):
    n = int(os.environ["S5D_MIG_ROWS"])
    pg = pg_cluster
    name = "migv_" + tmp_path.name[-8:].replace("-", "_").lower()
    pg.admin(f'CREATE DATABASE "{name}"')
    r = run_case(pg.url(name), pg_bin=str(pg.bin), workdir=tmp_path / "w", sales=n)
    assert_report(r)
    ev = os.environ.get("S5D_EVIDENCE_DIR")
    if ev:
        (Path(ev) / f"migration_0026_0027_rehearsal_{n}_pg.json").write_text(json.dumps(
            {k: v for k, v in r.items() if k.endswith("_seconds") or k in ("dialect", "ok", "from", "to")} | {"sales_rows": r["copy_before"]["counts"]["sales"]}, indent=2))
