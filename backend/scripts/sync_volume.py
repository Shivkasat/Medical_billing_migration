"""Volume run of the device sync agent between TWO desktop databases and one real sync server, all on real PostgreSQL (S5c).

    SYNC_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m scripts.sync_volume --events 100000 [--json out.json]     (from backend/, as a NON-root user)

Device A makes the events (sales with one item each, in commits of 500 like a busy day), pushes them with the real agent; device B pulls and applies them with the real
agent; then both states are compared (stock counters, sales, ledger integrity). In-process HTTP, so the numbers are the agent + database cost, not the network."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("SECRET_KEY", "x" * 40)
os.environ.setdefault("DATABASE_URL", "sqlite://")                         # the desktop databases are made by the rig; this one is never used
os.environ.setdefault("ALLOW_MEMORY_RATELIMIT", "true")
os.environ["MEDVERSE_LEDGER"] = "1"
os.environ["MEDVERSE_SYNC_CAPTURE"] = "1"

from tests import sync_pg_harness as H                                  # noqa: E402
from tests.sync_harness import Desk, ServerRig                          # noqa: E402
from tests.sync_pg_harness import say                                  # noqa: E402


import logging
logging.getLogger("httpx").setLevel(logging.WARNING)


def run(events: int, work: Path | None = None) -> dict:
    ok, why = H.can_run()
    if not ok:
        raise SystemExit(why)
    work = Path(work or tempfile.mkdtemp(prefix="sync_agent_volume_"))
    pg = H.ScratchPg(work, deadline_s=3000 + events / 20).start()
    out: dict = {"events": events}
    try:
        rig = ServerRig(work, pg=pg)
        a, b = Desk(rig, "A", work, pg=pg), Desk(rig, "B", work, pg=pg)
        pid = a.add_product("Paracetamol", price=10, cost=5)
        a.buy(pid, events + 100)
        from app.core import branch_stock as bs
        from app.models.business import Product, ProductBatch, Sale, SaleItem
        t0 = time.monotonic()
        made = 0
        while made < events:
            with a.sf() as db:
                prod = db.get(Product, pid)
                batch = db.query(ProductBatch).filter_by(product_id=pid).first()
                for i in range(min(500, events - made)):
                    n = made + i
                    s = Sale(client_id=a.cid, invoice_no=f"INV-V-{n:07d}", sale_date=datetime.now(timezone.utc), customer_name="Asha", branch_id=a.main, subtotal=10, discount=0,
                             discount_type="amount", discount_value=0, gst_percent=0, gst_amount=0, grand_total=10, payment_mode="Cash", payment_splits="[]", profit=5, status="paid", amount_paid=10.0)
                    db.add(s)
                    db.flush()
                    db.add(SaleItem(client_id=a.cid, sale_id=s.id, product_id=pid, product_name="Paracetamol", quantity=1, unit_price=10, purchase_price=5, total_price=10, batch_no="B1"))
                    batch.qty_remaining -= 1
                    bs.change(db, a.cid, prod, a.main, -1)
                made += min(500, events - made)
                db.commit()
            if made % 10000 == 0:
                say(f"made {made} events on A")
        out["make_seconds"] = round(time.monotonic() - t0, 1)
        out["outbox_rows_on_A"] = len(a.outbox())
        t0 = time.monotonic()
        a.agent.run_cycle()
        pushed = sum(1 for o in a.outbox() if o[2])
        out["push"] = {"events": pushed, "seconds": round(time.monotonic() - t0, 1), "events_per_second": round(pushed / (time.monotonic() - t0))}
        say(f"pushed: {out['push']}")
        t0 = time.monotonic()
        pages = 0
        while True:
            r = b.agent.pull_once()
            pages += 1
            if not r["ok"] or not r["more"]:
                break
        b.agent.retry_inbox()
        pull_s = time.monotonic() - t0
        sa, sb = a.state(), b.state()
        out["pull_and_apply_on_B"] = {"pages": pages, "seconds": round(pull_s, 1), "events_per_second": round(out["outbox_rows_on_A"] / pull_s)}
        out["states_equal"] = sa == sb
        out["ledger_integrity_B"] = sb["integrity"]
        out["stock_B"] = sb["products"]["Paracetamol"][0]
        out["sales_B"] = len(sb["sales"])
        # a second cycle must be a no-op (nothing doubled)
        before = len(b.state()["movements"])
        a.agent.run_cycle(); b.agent.run_cycle()
        out["second_cycle_noop"] = len(b.state()["movements"]) == before
        out["ok"] = out["states_equal"] and out["ledger_integrity_B"] and out["second_cycle_noop"] and out["stock_B"] == 100
        a.close(); b.close(); rig.close()
        return out
    finally:
        pg.stop()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=100000)
    ap.add_argument("--json")
    ns = ap.parse_args()
    res = run(ns.events)
    print(json.dumps(res, indent=2))
    if ns.json:
        Path(ns.json).write_text(json.dumps(res, indent=2))
