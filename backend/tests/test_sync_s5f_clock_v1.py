"""S5f-B3 for the LEGACY (schema 1) update path: a device whose own clock is days ahead must not keep its value just because its local stamp looks newer. SQLite always, PostgreSQL when SYNC_TEST_PG_BIN is set."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

from tests import sync_sim as S
from tests.sync_harness import sync_both
from tests.test_sync_s5d_conflicts import craft, hooks_on, legacy_upsert, pg_cluster, pgx, rig, two_synced  # noqa: F401  (fixtures + helpers)


def test_s5f_b3_a_legacy_v1_update_wins_over_a_local_stamp_that_is_days_ahead(rig):
    a, b, _ = two_synced(rig)
    with S.clock(timedelta(days=3)):
        b.edit_product(b.pid("P"), selling_price=15)                      # B's clock is 3 days ahead: its local stamp is in the future
    now = datetime.now(timezone.utc)
    payload = legacy_upsert(a, "P", selling_price=12, row_version=1000, updated_at=now.isoformat().replace("+00:00", "Z"))
    craft(a, "product.upserted", "product", payload["row"]["sync_uuid"], payload, occurred=now)   # a real, current, schema-1 update
    sync_both(b)
    assert b.product("P")["price"] == 12, "the stamp 3 days ahead on B is not a reason to keep B's value"
