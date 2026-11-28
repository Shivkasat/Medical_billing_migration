"""Child process of test_sync_s5e_kill.py: a real sync world on FILES (one SQLite file per desktop and one for the sync server), so the process can be killed with
SIGKILL at a named point and the next process finds only what reached the disk.

    python -m tests.crash_child setup  <dir> <scenario>        build the world (two desks in step, then some work); scenario = push | pull | maint
    python -m tests.crash_child crash  <dir> <scenario> <point> the same world, reopened, runs the step and is killed (SIGKILL) at <point>
    python -m tests.crash_child verify <dir>                    reopen, finish the work, and check everything (exit 0 = consistent)
Not a test module (no test_ prefix); never imported by the product."""
from __future__ import annotations

import json
import os
import signal
import sys
import uuid
from pathlib import Path

os.environ.update(APP_ENV="testing", SECRET_KEY="test-secret-key-not-for-production", DATABASE_URL="sqlite:///:memory:", SENTRY_DSN="", WEBSITE_SERVING_ENABLED="false",
                  WEBSITE_BUILD_RUNNER="off", MEDVERSE_LEDGER="1", MEDVERSE_SYNC_CAPTURE="1", MEDVERSE_SYNC_NUMBERING="1")

from sqlalchemy import create_engine, event, select, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from tests import sync_harness as H  # noqa: E402
from app.sync import capture, consistency as CS, ops, onboarding as OB  # noqa: E402
from app.sync.agent import Intervals, SyncAgent, TokenCache  # noqa: E402
from app.models.sync import SyncInbox, SyncOutbox  # noqa: E402

DIR = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(".")
_real_create, _real_server_engine = H.create_engine, H.server_engine
_CUR = {"name": "x"}
H.create_engine = lambda url, **kw: _real_create(f"sqlite:///{DIR / ('desk_' + _CUR['name'] + '.db')}", connect_args={"check_same_thread": False}) if url == "sqlite://" else _real_create(url, **kw)
H.server_engine = lambda url, **kw: _real_server_engine(f"sqlite:///{DIR / 'server.db'}" if url == "sqlite://" else url, **kw)


def die(point):
    sys.stdout.write(f"KILLING at {point}\n")
    sys.stdout.flush()
    os.kill(os.getpid(), signal.SIGKILL)


def make_desk(rig, name):
    _CUR["name"] = name
    return rig.mk_desk(name, DIR)


def reopen(rig, name, meta):
    """The same desktop in a new process: engine on the file, a NEW agent, nothing in memory from before."""
    d = H.Desk.__new__(H.Desk)
    d.rig, d.name, d.pg, d.db_name = rig, name, None, None
    d.licence_device_id = uuid.UUID(meta[name]["licence"])
    d.cid, d.main = meta[name]["cid"], meta[name]["main"]
    d.engine = _real_create(f"sqlite:///{DIR / ('desk_' + name + '.db')}", connect_args={"check_same_thread": False})
    d.sf = sessionmaker(bind=d.engine, autoflush=True)
    d.transport = H.InProc(rig)
    d.agent = SyncAgent(d.sf, d.transport, TokenCache(lambda: (rig.token(d.licence_device_id), 3600, "ok")), app_version="test", label=name)
    return d


def some_work(a):
    pid = a.pid("Paracetamol")
    a.add_product("Crocin", price=20, cost=8)
    a.buy(a.pid("Crocin"), 30, "C1")
    a.bill(pid, 4)
    a.bill(a.pid("Crocin"), 2, mode="split")


def onboard(d, tag):
    f = DIR / f"pair-{tag}.code"
    f.write_text("PAIR-CODE-123456", encoding="utf-8")
    ob = OB.Onboarding(d.sf, d.agent, pairing_file=f, backup=OB.SqliteBackup(d.engine, DIR / f"bk-{tag}"))
    ob.start()
    assert ob.run() == "live", ob.reason


def setup(scenario):
    rig = H.ServerRig(DIR)
    a = make_desk(rig, "A")
    os.environ["MEDVERSE_SYNC_CAPTURE"] = "0"                       # data made before sync existed
    a.add_product("Paracetamol", price=10, cost=5, barcode="8901")
    a.buy(a.pid("Paracetamol"), 100, "B1")
    a.sell(a.pid("Paracetamol"), 10, "A-1")
    os.environ["MEDVERSE_SYNC_CAPTURE"] = "1"
    onboard(a, "A")
    a.agent.push_all()
    b = make_desk(rig, "B")
    onboard(b, "B")
    H.sync_both(a, b)
    some_work(a)
    if scenario == "pull":
        a.agent.push_all()                                          # B has not pulled it yet
    if scenario == "maint":
        with a.sf() as db:
            db.execute(text("INSERT INTO customers (client_id, sync_uuid, name, mobile) VALUES (:c, :u, 'Raw', '9222222222')"), {"c": a.cid, "u": uuid.uuid4().hex})
            db.commit()
        H.sync_both(a, b)
    meta = {n: {"licence": str(d.licence_device_id), "cid": d.cid, "main": d.main} for n, d in (("A", a), ("B", b))}
    (DIR / "meta.json").write_text(json.dumps(meta))
    print("SETUP OK", scenario)


def world():
    meta = json.loads((DIR / "meta.json").read_text())
    rig = H.ServerRig(DIR)
    return rig, reopen(rig, "A", meta), reopen(rig, "B", meta)


def crash(scenario, point):
    rig, a, b = world()
    if point == "server:before_commit_push":
        armed = {"on": False}

        def before_commit(session):
            if armed["on"]:                                          # the first server transaction after the push left the desktop = the push itself
                die(point)
        event.listen(rig.app.state.ctx.sessionmaker, "before_commit", before_commit)
        a.agent.hook = lambda p: armed.update(on=True) if p == "push:before_send" else None
        a.agent.push_all()
    elif point.startswith("push:"):
        a.agent.hook = lambda p: die(point) if p == point else None
        a.agent.push_all()
    elif point.startswith("pull:"):
        b.agent.hook = lambda p: die(point) if p == point else None
        b.agent.pull_all()
    elif point == "maintenance:after_sweep":
        a.agent.iv = Intervals(maintenance_seconds=3600)
        a.agent.hook = lambda p: die(point) if p == point else None
        a.agent.maintenance_once()
    else:
        raise SystemExit(f"unknown point {point}")
    print("NOT KILLED (the point was never reached)")
    sys.exit(3)


def server_event_uuids(rig):
    from sync_server.models import Event
    with rig.engine.connect() as c:
        return [str(u) for u in c.execute(select(Event.event_uuid)).scalars().all()]


def verify():
    rig, a, b = world()
    for d in (a, b):                                                  # after a restart the scheduler runs again (it was never marked done if it died)
        d.agent.iv = Intervals(maintenance_seconds=3600)
        d.agent.maintenance_once()
    H.sync_both(a, b, rounds=4)
    sa, sb = a.state(), b.state()
    assert sa == sb, "the two desktops hold different data"
    for d in (a, b):
        assert d.state()["integrity"] is True, f"{d.name}: ledger integrity"
        with d.sf() as db:
            assert db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).count() == 0, f"{d.name}: unpushed events left"
            assert db.query(SyncInbox).filter(SyncInbox.status.notin_(("applied", "conflict"))).count() == 0, f"{d.name}: unapplied events left"
            assert CS.ledger_check(db, d.cid)["mismatches"] == 0, f"{d.name}: ledger check"
        r = ops.integrity_check(d.agent)
        assert r["state"] == "match", f"{d.name}: integrity {json.dumps(r)[:800]}"
    ev = server_event_uuids(rig)
    assert len(ev) == len(set(ev)), "an event is on the server twice"
    with a.sf() as da, b.sf() as db_:
        written = {str(o.event_uuid) for s in (da, db_) for o in s.query(SyncOutbox)}
    assert set(ev) == written, f"server log differs from what the devices wrote: server-only {len(set(ev) - written)}, device-only {len(written - set(ev))}"
    print("VERIFY OK events=%d products=%d sales=%d" % (len(ev), len(sa["products"]), len(sa["sales"])))


if __name__ == "__main__":
    phase = sys.argv[1]
    if phase == "setup":
        setup(sys.argv[3])
    elif phase == "crash":
        crash(sys.argv[3], sys.argv[4])
    elif phase == "verify":
        verify()
