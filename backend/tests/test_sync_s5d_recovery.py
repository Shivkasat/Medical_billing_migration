"""S5d-4 (recovery R5) and S5d-7 (printed numbers never change through recovery): restored old desktop backup, wiped device with the same identity, server restored from a
backup (cursor_ahead), own-events recovery, numbering counter recovered. SQLite always, real PostgreSQL when SYNC_TEST_PG_BIN is set."""
from __future__ import annotations

import re
from datetime import date

import pytest
from sqlalchemy import text

from tests.sync_harness import TENANT, sync_both
from tests.test_sync_s5d_onboarding import (Crash, backup_for, hooks_on, make_first, make_joiner, onboard, pg_cluster, pgx, rig, seed_offline)  # noqa: F401  (fixtures)
from app.models.business import Sale
from app.models.sync import SyncOutbox
from app.sync import capture, recovery as RC

FROZEN_DAY = date(2026, 11, 1)
TODAY = FROZEN_DAY.strftime("%Y%m%d")


@pytest.fixture(autouse=True)
def fixed_numbering_day(monkeypatch):
    # Collection and execution can straddle midnight or a suspended laptop.
    monkeypatch.setattr("app.core.billing._today", lambda: FROZEN_DAY)


def printed(d):
    with d.sf() as db:
        return sorted(s.display_invoice_no for s in db.query(Sale))


def last_n(no):
    return int(re.search(r"-(\d{4})(?:~.*)?$", no).group(1))


def start_world(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    for _ in range(2):
        a.bill(a.pid("Paracetamol"), 1)
    a.agent.run_cycle()
    return a


# ───────────────────────── restored old backup ─────────────────────────
def test_restored_old_backup_is_detected_numbers_do_not_repeat_and_owner_recovery_pulls_own_events_back(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    bk = backup_for(a, tmp_path, pgx)
    info = bk.backup("old")
    for _ in range(2):
        a.bill(a.pid("Paracetamol"), 1)
    a.agent.run_cycle()
    before = printed(a)
    assert before == ["A-1", f"INV-A-{TODAY}-0001", f"INV-A-{TODAY}-0002", f"INV-A-{TODAY}-0003", f"INV-A-{TODAY}-0004"]
    if rig.pgx is not None:
        a.engine.dispose()
    bk.restore(info)                                                             # the computer got its OLD backup back
    assert printed(a) == before[:3], "the restored database does not know the two newest bills"
    a.agent.heartbeat()
    with a.sf() as db:
        s = RC.assess(db)
        assert s["suspected_restore"] and s["recovery_needed"] == "restored_backup" and s["numbering_gap"]
        db.commit()
    # until the owner recovers, a new bill must not reuse 0003 / 0004: it goes to the gap range
    sid, key = a.bill(a.pid("Paracetamol"), 1)
    with a.sf() as db:
        no = db.get(Sale, sid).display_invoice_no
    assert no == f"INV-A-{TODAY}-9000" and no not in before
    ex = RC.verify_exact(a.agent, a.sf)
    assert ex["missing_locally"] >= 2 and ex["own_events_on_server"] >= ex["missing_locally"]
    out = RC.confirm(a.agent, a.sf, "owner")
    assert out["events_stored"] > 0
    assert set(before) <= set(printed(a)), "every printed number is back, exactly as printed"
    assert len(printed(a)) == len(set(printed(a))) == 6
    with a.sf() as db:
        assert not capture.get_state(db, "recovery_needed") and not capture.get_state(db, "numbering_gap")
    sid2, _ = a.bill(a.pid("Paracetamol"), 1)
    with a.sf() as db:
        assert db.get(Sale, sid2).display_invoice_no == f"INV-A-{TODAY}-9001", "the counter is recovered above the highest number that exists"
    a.agent.run_cycle()
    assert a.state()["integrity"]


def test_recovery_needs_the_owner_and_a_healthy_device_is_not_flagged(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    a.agent.heartbeat()
    with a.sf() as db:
        assert RC.assess(db)["suspected_restore"] is False
        db.commit()
    with pytest.raises(RC.RecoveryError):
        RC.confirm(a.agent, a.sf, "")


def test_a_lost_ack_is_not_mistaken_for_a_restore(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    a.bill(a.pid("Paracetamol"), 1)
    a.transport.fail_after_server = 1                                            # the server stores the batch, the answer is lost
    a.agent.push_once()
    a.agent._cool_until = 0
    a.agent.heartbeat()
    with a.sf() as db:
        assert RC.assess(db)["suspected_restore"] is False
        db.commit()


# ───────────────────────── wiped device, same identity ─────────────────────────
def test_a_wiped_device_takes_over_its_old_identity_and_gets_its_own_history_and_numbering_back(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    before = printed(a)
    with a.sf() as db:
        info = capture.device_info(db)
        dev_id, code = str(info.device_id), info.device_code
        db.commit()
    a2 = seed_offline(monkeypatch, lambda: rig.mk("A2"))                          # a new computer: empty database, new licence device id
    # the owner moves the identity to the new licence device on the server (owner-only ops endpoint)
    r = rig.client.post(f"/v1/ops/tenants/{TENANT}/devices/{dev_id}/rebind", json={"licence_device_id": str(a2.licence_device_id)}, headers=rig.ops())
    assert r.status_code == 200, r.text
    out = RC.recover_identity(a2.agent, a2.sf, dev_id, "owner")
    assert out["events_stored"] > 0
    with a2.sf() as db:
        assert capture.device_info(db).device_code == code and str(capture.device_info(db).device_id) == dev_id
    assert printed(a2) == before
    assert a2.state()["sales"].keys() == a.state()["sales"].keys()
    sid, _ = a2.bill(a2.pid("Paracetamol"), 1)
    with a2.sf() as db:
        no = db.get(Sale, sid).display_invoice_no
    assert no.startswith(f"INV-{code}-{TODAY}-") and no not in before and last_n(no) > 2


def test_identity_recovery_refuses_a_device_that_has_data_or_an_identity(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    with a.sf() as db:
        dev = str(capture.device_info(db).device_id)
        db.commit()
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    with pytest.raises(RC.RecoveryError, match="will not be replaced"):
        RC.recover_identity(b.agent, b.sf, dev, "owner")
    with pytest.raises(RC.RecoveryError):
        RC.recover_identity(a.agent, a.sf, dev, "owner")
    with pytest.raises(RC.RecoveryError, match="not a device id"):
        RC.recover_identity(a.agent, a.sf, "nope", "owner")


def test_a_new_identity_is_never_created_automatically(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    with a.sf() as db:
        before = str(capture.device_info(db).device_id)
        db.commit()
    a.agent.heartbeat()
    a.agent.run_cycle()
    with a.sf() as db:
        from app.models.sync import DeviceInfo
        assert db.query(DeviceInfo).count() == 1 and str(capture.device_info(db).device_id) == before


# ───────────────────────── server restored from backup ─────────────────────────
def restore_server_to(rig, n):
    """What a restore of the server database from an older backup looks like: events beyond seq n are gone, the counters are consistent with that."""
    with rig.engine.begin() as c:
        c.execute(text("DELETE FROM events WHERE seq > :n"), {"n": n})
        c.execute(text("UPDATE tenants SET last_seq = :n"), {"n": n})
        c.execute(text("UPDATE devices SET events_pushed = (SELECT count(*) FROM events e WHERE e.tenant_id = devices.tenant_id AND e.device_id = devices.device_id)"))


def test_a_restored_server_stops_the_devices_and_the_owner_recovery_resends_everything(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    from tests.sync_harness import Desk
    b = rig.mk("B")
    assert onboard(b, tmp_path, pgx).run() == "live"
    sync_both(a, b)
    a.bill(a.pid("Paracetamol"), 1)
    b.bill(b.pid("Paracetamol"), 1)
    sync_both(a, b)
    with rig.engine.connect() as c:
        top = c.execute(text("SELECT last_seq FROM tenants")).scalar_one()
    restore_server_to(rig, top - 3)                                               # the server lost its last 3 events
    a.agent.run_cycle()
    assert a.agent.blocked() == "cursor_ahead"
    with pytest.raises(RC.RecoveryError):
        RC.confirm(a.agent, a.sf, "owner")                                        # not before the server-restore recovery
    for d in (a, b):
        d.agent.run_cycle()
        assert d.agent.blocked() == "cursor_ahead"
        out = RC.rewind_after_server_restore(d.agent, d.sf, "owner")
        assert out["events_to_resend"] > 0
    sync_both(a, b, rounds=4)
    assert a.agent.blocked() is None and b.agent.blocked() is None
    assert a.state() == b.state()
    with rig.engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM events")).scalar_one() >= top
    assert len(printed(a)) == len(set(printed(a)))


def test_rewind_refuses_when_the_device_is_not_waiting_on_a_restored_server(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    with pytest.raises(RC.RecoveryError):
        RC.rewind_after_server_restore(a.agent, a.sf, "owner")


# ───────────────────────── S5d-7: numbers through everything else ─────────────────────────
def test_printed_numbers_are_exactly_the_same_before_and_after_sync_and_a_second_device_joining(rig, tmp_path, pgx, monkeypatch):
    a = start_world(rig, tmp_path, pgx, monkeypatch)
    before = printed(a)
    b = rig.mk("B")
    onboard(b, tmp_path, pgx).run()
    b.bill(b.pid("Paracetamol"), 1)
    sync_both(a, b, rounds=3)
    assert set(before) <= set(printed(a)) and set(before) <= set(printed(b))
    assert printed(a) == printed(b)
    assert any(n.startswith("INV-B-") for n in printed(a)) and "A-1" in printed(a)
