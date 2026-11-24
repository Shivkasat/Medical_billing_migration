"""Push/pull timings at volume on REAL PostgreSQL (in-process HTTP: the real app, the real database, no network).

    SYNC_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m scripts.volume --events 1000000 [--json out.json]     (run from sync-server/, as a non-root user)

One store receives all events (the worst case for the per-store lock and the cursor); a second store gets a share too, to show that depth in one store does not
slow the other. Then: full pull of the big store page by page (timings by depth), a pull at the very end, a concurrent run (two writers + a reader), the size of the
database and EXPLAIN of the pull query. Whole run has a deadline (a hang becomes an error); the scratch server is always stopped.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient                      # noqa: E402
from sqlalchemy import text                                    # noqa: E402

from sync_server import migrate                                # noqa: E402
from sync_server.config import Settings                        # noqa: E402
from sync_server.db import make_engine                         # noqa: E402
from sync_server.keys import LocalSigner                       # noqa: E402
from sync_server.main import create_app                        # noqa: E402
from sync_server.tokens import encode_sync_token               # noqa: E402
from tests.pg_harness import ScratchPg, can_run, say           # noqa: E402


def pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))] * 1000, 1)


def summary(xs):
    return {"n": len(xs), "p50_ms": pct(xs, 0.5), "p95_ms": pct(xs, 0.95), "max_ms": round(max(xs) * 1000, 1), "mean_ms": round(statistics.mean(xs) * 1000, 1)}


class Dev:
    def __init__(self, signer, tenant, client):
        self.signer, self.tenant, self.client = signer, tenant, client
        self.lic, self.id = uuid.uuid4(), uuid.uuid4()
        self._tok, self._at = None, 0.0

    @property
    def headers(self):
        if self._tok is None or time.monotonic() - self._at > 1500:
            now = datetime.now(timezone.utc)
            self._tok = encode_sync_token(self.signer, tenant_id=self.tenant, licence_device_id=str(self.lic), licence_id=str(uuid.uuid4()),
                                          licence_expires_at=now + timedelta(days=30), issued_at=now, ttl_seconds=3600)
            self._at = time.monotonic()
        return {"Authorization": "Bearer " + self._tok}

    def register(self):
        r = self.client.post("/v1/devices/register", json={"device_id": str(self.id)}, headers=self.headers)
        assert r.status_code == 200, r.text

    def batch(self, n, start):
        now = "2026-11-21T09:00:00Z"
        return [{"event_uuid": str(uuid.uuid4()), "device_id": str(self.id), "event_type": ("sale.created", "sale.payment_added", "product.upserted")[(start + i) % 3],
                 "entity_type": "sale", "entity_uuid": str(uuid.uuid4()), "schema_version": 1, "occurred_at": now,
                 "payload": {"invoice_no": f"INV-{start + i}", "customer_uuid": str(uuid.uuid4()), "note": "x" * 300,
                             "items": [{"product_uuid": str(uuid.uuid4()), "qty": 2, "unit_price": "12.50"}, {"product_uuid": str(uuid.uuid4()), "qty": 1, "unit_price": "40.00"}],
                             "movements": [{"movement_uuid": str(uuid.uuid4()), "product_uuid": str(uuid.uuid4()), "batch_uuid": None, "branch_uuid": None, "qty_delta": -2, "reason": "sale"}]}}
                for i in range(n)]

    def push_n(self, total, size=500, progress=None):
        times, sent = [], 0
        while sent < total:
            n = min(size, total - sent)
            evs = self.batch(n, sent)
            t0 = time.perf_counter()
            r = self.client.post("/v1/events/push", json={"events": evs}, headers=self.headers)
            times.append(time.perf_counter() - t0)
            assert r.status_code == 200 and r.json()["accepted"] == n, r.text[:300]
            sent += n
            if progress and len(times) % 200 == 0:
                progress(sent, times)
        return times


def run(events: int = 1_000_000, workdir: Path | None = None, deadline_s: float | None = None) -> dict:
    ok, why = can_run()
    if not ok:
        raise SystemExit(why)
    work = Path(workdir or tempfile.mkdtemp(prefix="sync_volume_"))
    pg = ScratchPg(work, deadline_s=deadline_s or (1800 + events / 200)).start()
    out: dict = {"events_in_big_store": events, "payload": "about 1.1 KB JSON per event, 500 events per batch", "postgres": None}
    signer = LocalSigner("lic-vol-1")
    keyf = work / "keys.json"
    keyf.write_text(json.dumps(signer.public_key_file_doc("licence")))
    try:
        pg.admin("CREATE DATABASE vol")
        url = pg.url("vol")
        migrate.upgrade(url)
        engine = make_engine(url, lock_timeout_ms=60_000, statement_timeout_ms=300_000)
        out["postgres"] = engine.connect().execute(text("show server_version")).scalar()
        app = create_app(Settings(env="test", database_url=url, device_keys_file=keyf), engine=engine)
        client = TestClient(app, raise_server_exceptions=False)
        big = [Dev(signer, "CL-BIGSTORE", client) for _ in range(3)]
        small = Dev(signer, "CL-SMALL001", client)
        for d in big + [small]:
            d.register()
        t_start = time.monotonic()
        say(f"pushing {events} events into CL-BIGSTORE (3 devices, round robin) ...")
        per_dev = events // 3
        all_times: list[float] = []

        def prog(sent, times):
            say(f"  {sent} events pushed by one device, last 200 batches p50 {pct(times[-200:], 0.5)} ms")
        for d in big:
            all_times += d.push_n(per_dev if d is not big[-1] else events - 2 * per_dev, progress=prog)
        push_s = time.monotonic() - t_start
        out["push_big_store"] = {"events": events, "seconds": round(push_s, 1), "events_per_second": round(events / push_s), "batch_of_500": summary(all_times),
                                 "first_100_batches_p50_ms": pct(all_times[:100], 0.5), "last_100_batches_p50_ms": pct(all_times[-100:], 0.5)}
        say(f"push done: {out['push_big_store']}")
        small_times = small.push_n(50_000)
        out["push_second_store_while_the_first_is_deep"] = {"events": 50_000, "batch_of_500": summary(small_times)}
        with engine.begin() as c:
            c.execute(text("ANALYZE"))
            last = c.execute(text("select last_seq from tenants where tenant_id='CL-BIGSTORE'")).scalar()
        out["last_seq_big_store"] = last
        # ---- pull the whole log page by page (device `reader` is the small store's device? no: a 4th device of the big store)
        reader = Dev(signer, "CL-BIGSTORE", client)
        reader.register()
        cur, pages, got = 0, [], 0
        depth_marks: dict[str, float] = {}
        t0 = time.monotonic()
        while True:
            t1 = time.perf_counter()
            r = client.get("/v1/events/pull", params={"after": cur, "limit": 500}, headers=reader.headers)
            dt = time.perf_counter() - t1
            body = r.json()
            assert r.status_code == 200, r.text[:300]
            pages.append(dt)
            got += len(body["events"])
            for pc in (0, 25, 50, 75, 99):
                if f"{pc}%" not in depth_marks and cur >= last * pc / 100:
                    depth_marks[f"{pc}%"] = round(dt * 1000, 1)
            cur = body["next_cursor"]
            if not body["has_more"]:
                break
        full = time.monotonic() - t0
        assert got == events, (got, events)
        out["pull_full_log"] = {"events": got, "pages": len(pages), "seconds": round(full, 1), "events_per_second": round(got / full), "page_of_500": summary(pages),
                                "page_ms_at_depth": depth_marks}
        tail = []
        for _ in range(50):
            t1 = time.perf_counter()
            r = client.get("/v1/events/pull", params={"after": last - 10, "limit": 500}, headers=reader.headers)
            tail.append(time.perf_counter() - t1)
            assert len(r.json()["events"]) == 10
        out["pull_10_new_events_at_the_end_of_a_1M_log"] = summary(tail)
        # ---- two writers + one reader at volume
        errors: list = []
        stop = threading.Event()
        seen_seq: list[int] = []

        def writer(d, n):
            try:
                with TestClient(app, raise_server_exceptions=False) as c:
                    dd = Dev(signer, d.tenant, c)
                    dd.lic, dd.id = d.lic, d.id
                    dd.push_n(n)
            except Exception as exc:                          # noqa: BLE001
                errors.append(repr(exc))

        def read():
            c2 = TestClient(app, raise_server_exceptions=False)
            cur2 = last
            while True:
                done = stop.is_set()
                b = c2.get("/v1/events/pull", params={"after": cur2, "limit": 500}, headers=reader.headers).json()
                seen_seq.extend(e["seq"] for e in b["events"])
                cur2 = b["next_cursor"]
                if done and not b["has_more"]:
                    return
        rt = threading.Thread(target=read)
        ws = [threading.Thread(target=writer, args=(big[i], 20_000)) for i in range(2)]
        t0 = time.monotonic()
        rt.start()
        [w.start() for w in ws]
        [w.join() for w in ws]
        stop.set()
        rt.join()
        conc = time.monotonic() - t0
        expected = [s for s in range(last + 1, last + 40_001)]
        mine = [s for s in seen_seq if s > last]
        out["two_writers_and_a_reader_at_volume"] = {"events_pushed": 40_000, "seconds": round(conc, 1), "errors": errors, "reader_saw_every_seq_once_in_order": mine == expected}
        with engine.connect() as c:
            out["database_size_mb"] = round(c.execute(text("select pg_database_size('vol')")).scalar() / 1e6)
            out["events_table_mb"] = round(c.execute(text("select pg_total_relation_size('events')")).scalar() / 1e6)
            plan = c.execute(text("EXPLAIN (ANALYZE, BUFFERS) select * from events where tenant_id='CL-BIGSTORE' and seq > 500000 and seq <= %d and device_id <> '%s' order by seq limit 500" % (last, reader.id))).all()
            out["explain_pull_at_depth_500000"] = [r[0] for r in plan][:8]
            out["total_events_in_table"] = c.execute(text("select count(*) from events")).scalar()
        engine.dispose()
        out["ok"] = not errors and mine == expected
        return out
    finally:
        pg.stop()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=1_000_000)
    ap.add_argument("--json")
    a = ap.parse_args()
    res = run(a.events)
    print(json.dumps(res, indent=2))
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2))
