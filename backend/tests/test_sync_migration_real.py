"""S5a: migration 0025 on REAL PostgreSQL 16 (small volume; the big run is `python -m scripts.lan_load.migration_volume --products 100000 --sales 300000`).
Skipped without MEDVERSE_TEST_PG_BIN and as root."""
from __future__ import annotations

import os

import pytest

PG_BIN = os.environ.get("MEDVERSE_TEST_PG_BIN", "").strip()

pytestmark = [
    pytest.mark.skipif(not PG_BIN, reason="set MEDVERSE_TEST_PG_BIN to a PostgreSQL 16 bin folder to run the real-server tests"),
    pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="PostgreSQL refuses to run as root"),
]


def test_upgrade_backfills_unique_sync_uuids_and_an_opening_ledger_that_equals_the_counters(tmp_path, capsys):
    from scripts.lan_load.migration_volume import run
    with capsys.disabled():                                                           # the stage messages show live, without `pytest -s`
        print("\n", flush=True)
        r = run(products=1500, sales=3000, workdir=tmp_path)
    assert r["isolation"]["inside_scratch_folder"] is True                            # it talked to the scratch server only, never to your own PostgreSQL
    assert r["isolation"]["port"] not in (5432, 54329)
    assert r["unique_sync_uuids_everywhere"] is True
    assert r["integrity"]["ok"] and r["integrity"]["mismatches"] == 0 and r["integrity"]["checked"] == {"products": 1500, "batches": 1500, "branches": 1500}
    assert r["movements"]["sum"] == r["stock_total"]                                  # the ledger starts equal to the shop's stock
    assert r["second_reconcile_inserts"] == 0                                         # idempotent
    assert r["alembic_check"] == "no drift"                                           # models and migrations agree on real PostgreSQL
    assert r["tables_with_sync_uuid"]["sale_items"]["rows"] == 9000


def test_the_scratch_server_is_stopped_even_when_a_stage_fails(tmp_path, monkeypatch, capsys):
    """Make a stage blow up after the server is up: run() must re-raise AND leave no postmaster behind."""
    from scripts.lan_load import migration_volume as mv
    from app.desktop import pg_manager

    seen = {}
    real_load = mv.load

    def boom(*a, **k):
        seen["pid"] = pg_manager.read_pid_file_pid(next(tmp_path.rglob("postmaster.pid")))
        raise RuntimeError("simulated failure while loading")

    monkeypatch.setattr(mv, "load", boom)
    with pytest.raises(RuntimeError, match="simulated failure"):
        mv.run(products=20, sales=20, workdir=tmp_path)
    assert seen["pid"]
    assert not any(tmp_path.rglob("postmaster.pid")), "the scratch PostgreSQL was left running"
    assert "FAILED in stage" in capsys.readouterr().err
    monkeypatch.setattr(mv, "load", real_load)
