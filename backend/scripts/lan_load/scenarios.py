"""The S4c scenarios. Each returns {"name", "ok", "numbers": {...}, "violations": [...], "notes": str}. `ok` is False when an invariant broke."""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time

from app.desktop import lan_cert
from scripts.lan_load.harness import Biller, Install, audit, make_billers, parallel


def _result(name, numbers, violations, notes=""):
    return {"name": name, "ok": not violations, "numbers": numbers, "violations": violations, "notes": notes}


def _statuses(rs):
    out: dict[str, int] = {}
    for st, _ in rs:
        k = "5xx" if st >= 500 else ("conn_err" if st == 0 else str(st))
        out[k] = out.get(k, 0) + 1
    return out


# ───────────────────────── concurrency ─────────────────────────
def s1_many_billers_fefo(inst: Install, cid: int, billers=8, total=100):
    pid = inst.new_product(cid, "S1 FEFO", [("A", 40, 30), ("B", 40, 60), ("C", 40, 90)])
    bs = make_billers(inst, billers)
    per = [total // billers + (1 if i < total % billers else 0) for i in range(billers)]
    t0 = time.monotonic()
    res = parallel([(lambda b=b, n=n: [b.sell(pid) for _ in range(n)]) for b, n in zip(bs, per)])
    dur = time.monotonic() - t0
    flat = [x for r in res for x in r]
    a = audit(inst, cid)
    inv = inst.sql("SELECT s.invoice_no FROM sales s JOIN sale_items i ON i.sale_id=s.id WHERE i.product_id=%s", (pid,))
    batches = dict(inst.sql("SELECT batch_no, qty_remaining FROM product_batches WHERE product_id=%s", (pid,)))
    v = list(a["violations"])
    st = _statuses(flat)
    if st != {"200": total}:
        v.append(f"not every sale succeeded: {st}")
    if len({r[0] for r in inv}) != len(inv) or len(inv) != total:
        v.append(f"invoice numbers: {len(inv)} rows, {len({r[0] for r in inv})} distinct, expected {total}")
    if batches != {"A": 0, "B": 0, "C": 20}:
        v.append(f"FEFO order broken: {batches}")
    return _result("S1 8 billers x 100 sales, FEFO + invoice uniqueness", {"sales": total, "billers": billers, "seconds": round(dur, 1), "sales_per_second": round(total / dur, 1),
                                                                         "statuses": st, "batches_left": batches, "distinct_invoices": len({r[0] for r in inv})}, v)


def s2_last_unit_race(inst: Install, cid: int, billers=12, stock=5):
    pid = inst.new_product(cid, "S2 last units", [("L1", stock, 40)])
    bs = make_billers(inst, billers)
    res = parallel([(lambda b=b: b.sell(pid)) for b in bs])
    st = _statuses(res)
    a = audit(inst, cid)
    left = inst.sql("SELECT stock_qty FROM products WHERE id=%s", (pid,))[0][0]
    v = list(a["violations"])
    if st.get("200", 0) != stock or left != 0 or any(k in st for k in ("5xx", "conn_err")):
        v.append(f"expected exactly {stock} successes, 0 stock, no 5xx: statuses {st}, stock left {left}")
    return _result("S2 12 billers race for 5 units", {"statuses": st, "stock_left": left}, v)


def s3_sales_vs_refunds(inst: Install, cid: int, n=20):
    pid = inst.new_product(cid, "S3 refunds", [("R1", 300, 50)])
    seed = Biller(inst); seed.login()
    ids = []
    for _ in range(n):
        st, body = seed.sell(pid)
        assert st == 200, (st, body)
        ids.append(body["sale_id"])
    items = {sid: iid for iid, sid in inst.sql("SELECT id, sale_id FROM sale_items WHERE product_id=%s", (pid,))}
    bs = make_billers(inst, 12)                    # 12 signed-in PCs; the 40 requests are spread over them and run at the same moment
    tasks = [(lambda b=bs[i % 12], sid=sid: b.post(f"/api/sales/{sid}/refund", {"items": [{"sale_item_id": items[sid], "quantity": 1}], "reason": "load"}))
             for i, sid in enumerate(ids)]
    tasks += [(lambda b=bs[i % 12]: b.sell(pid)) for i in range(n)]
    res = parallel(tasks)
    st = _statuses(res)
    left = inst.sql("SELECT stock_qty FROM products WHERE id=%s", (pid,))[0][0]
    a = audit(inst, cid)
    v = list(a["violations"])
    if st != {"200": 2 * n} or left != 300 - n - n + n:
        v.append(f"expected {2*n} successes and stock {300 - n}: statuses {st}, stock {left}")
    seed.close()
    return _result("S3 20 refunds + 20 sales at once", {"statuses": st, "stock_left": left, "expected": 300 - n}, v)


def s4_purchase_vs_sale(inst: Install, cid: int, buys=10, sells=40):
    pid = inst.new_product(cid, "S4 purchase vs sale", [("P0", 50, 40)])
    bs = make_billers(inst, 12)
    tasks = [(lambda b=bs[i % 12]: b.post("/api/purchases", {"product_id": pid, "quantity": 10, "purchase_cost": 4, "batch_no": "NEWB", "expiry_date": "2030-01-01"}))
             for i in range(buys)]
    tasks += [(lambda b=bs[i % 12]: b.sell(pid)) for i in range(sells)]
    res = parallel(tasks)
    st = _statuses(res)
    left = inst.sql("SELECT stock_qty FROM products WHERE id=%s", (pid,))[0][0]
    nbatch = inst.sql("SELECT count(*) FROM product_batches WHERE product_id=%s AND batch_no='NEWB'", (pid,))[0][0]
    a = audit(inst, cid)
    v = list(a["violations"])
    exp = 50 + 10 * buys - sells
    if st != {"200": buys + sells} or left != exp:
        v.append(f"expected {buys + sells} successes and stock {exp}: statuses {st}, stock {left}")
    if nbatch != 1:
        v.append(f"the same batch number was created {nbatch} times (should be one batch row)")
    return _result("S4 10 purchases + 40 sales at once", {"statuses": st, "stock_left": left, "expected": exp, "NEWB_rows": nbatch}, v)


def s5_same_key_at_once(inst: Install, cid: int, tries=12):
    pid = inst.new_product(cid, "S5 same key", [("K1", 100, 40)])
    bs = make_billers(inst, tries)
    before = inst.sql("SELECT count(*) FROM sales WHERE client_id=%s", (cid,))[0][0]
    res = parallel([(lambda b=b: b.sell(pid, key="same-key-at-once-1")) for b in bs])
    st = _statuses(res)
    after = inst.sql("SELECT count(*) FROM sales WHERE client_id=%s", (cid,))[0][0]
    again = bs[0].sell(pid, key="same-key-at-once-1")
    final = inst.sql("SELECT count(*) FROM sales WHERE client_id=%s", (cid,))[0][0]
    a = audit(inst, cid)
    v = list(a["violations"])
    if after - before != 1 or final - before != 1 or any(k in st for k in ("5xx", "conn_err")) or again[0] != 200:
        v.append(f"one key must make exactly one sale: new sales {after - before} (then {final - before}), statuses {st}, later retry {again[0]}")
    return _result("S5 12 requests, ONE Idempotency-Key", {"statuses": st, "sales_created": after - before, "later_retry_status": again[0]}, v)


def s6_double_click_everywhere(inst: Install, cid: int, billers=8, each=10):
    pid = inst.new_product(cid, "S6 double click", [("D1", 500, 40)])
    bs = make_billers(inst, billers)
    before = inst.sql("SELECT count(*) FROM sales WHERE client_id=%s", (cid,))[0][0]

    def one(b: Biller, bi: int):
        out = []
        for i in range(each):
            key = f"dbl-{bi}-{i}-xxxx"
            out += parallel([lambda: b.sell(pid, key=key), lambda: b.sell(pid, key=key)])
        return out
    res = parallel([(lambda b=b, i=i: one(b, i)) for i, b in enumerate(bs)])
    flat = [x for r in res for x in r]
    st = _statuses(flat)
    made = inst.sql("SELECT count(*) FROM sales WHERE client_id=%s", (cid,))[0][0] - before
    a = audit(inst, cid)
    v = list(a["violations"])
    if made != billers * each or any(k in st for k in ("5xx", "conn_err")):
        v.append(f"{billers * each} distinct bills expected, {made} made; statuses {st}")
    return _result("S6 every bill double-clicked (160 requests, 80 bills)", {"requests": len(flat), "sales_created": made, "statuses": st}, v)


def s7_sessions_under_load(inst: Install, cid: int, billers=8):
    pid = inst.new_product(cid, "S7 sessions", [("S1", 400, 40)])
    bs = make_billers(inst, billers, fresh=True)
    owner = bs[0]
    stop = threading.Event()
    codes: list[list[int]] = [[] for _ in bs]

    def work(i):
        while not stop.is_set():
            codes[i].append(bs[i].sell(pid)[0])
    ths = [threading.Thread(target=work, args=(i,)) for i in range(1, billers)]
    [t.start() for t in ths]
    time.sleep(1.5)
    st, body = owner.get("/api/lan/sessions")
    rows = body["sessions"] if body else []
    victim = next((r for r in rows if not r["this_device"]), None)
    revoke = owner.post(f"/api/lan/sessions/{victim['id']}/revoke", {})[0] if victim else None
    time.sleep(1.5)
    stop.set()
    [t.join() for t in ths]
    a = audit(inst, cid)
    v = list(a["violations"])
    dead = [i for i in range(1, billers) if 403 in codes[i]]
    live = [i for i in range(1, billers) if 403 not in codes[i] and codes[i].count(200) > 0]
    if st != 200 or len(rows) < billers or revoke != 200 or len(dead) != 1 or len(live) != billers - 2 or any(c >= 500 or c == 0 for cs in codes for c in cs):
        v.append(f"sessions list {st} rows {len(rows)}, revoke {revoke}, ended sessions {dead}, still billing {len(live)}")
    total = sum(c.count(200) for c in codes)
    for b in bs:
        b.close()
    return _result("S7 owner ends one PC's session while 7 PCs bill", {"sessions_listed": len(rows), "sales_made": total, "ended": len(dead)}, v)


# ───────────────────────── failure drills ─────────────────────────
class Stream:
    """Billers that keep selling with a fresh Idempotency-Key per bill and retry the SAME key until the server gives a definitive answer."""

    def __init__(self, inst: Install, pid: int, n: int, prefix: str, deadline: float = 240):
        self.inst, self.pid, self.prefix, self.deadline = inst, pid, prefix, deadline
        self.billers = make_billers(inst, n)      # pooled: not closed by finish()
        self.stop = threading.Event()
        self.done: dict[str, int] = {}        # key -> final status
        self.errors = 0                       # attempts that did not get a definitive answer (outage)
        self.unknown_checked = 0              # times the owner had to look at the bill list after an "unknown outcome"
        self.lock = threading.Lock()
        self.threads = [threading.Thread(target=self._run, args=(i,)) for i in range(n)]

    def _run(self, i: int) -> None:
        """Behaves like a careful owner: same key while the answer is unknown; after a 409 'unknown outcome' LOOK at the bill list (here: the
        database, by the customer name = the key) and press Save as a NEW bill only when the bill is not there."""
        b, k = self.billers[i], 0
        while not self.stop.is_set():
            key = f"{self.prefix}-{i}-{k}-key"
            end = time.monotonic() + self.deadline
            while time.monotonic() < end:
                st, body = b.sell(self.pid, key=key, name=key)
                code = (body or {}).get("code") if isinstance(body, dict) else None
                if st == 200 or (st in (400, 403, 404, 422)):
                    with self.lock:
                        self.done[key] = st
                    break
                if st == 409 and code == "unknown_outcome":
                    try:
                        n = self.inst.sql("SELECT count(*) FROM sales WHERE customer_name=%s", (key,))[0][0]
                    except Exception:
                        time.sleep(0.4)
                        continue
                    with self.lock:
                        self.unknown_checked += 1
                        if n >= 1:
                            self.done[key] = 200 if n == 1 else -2         # saved after all (confirmed by looking) / saved TWICE (a bug)
                    if n >= 1:
                        break
                    key = key + "r"                                         # not there: a new bill, a new key
                    continue
                with self.lock:
                    self.errors += 1
                time.sleep(0.4)
            k += 1

    def start(self):
        [t.start() for t in self.threads]

    def finish(self):
        self.stop.set()
        [t.join() for t in self.threads]


def _drill(name, inst, cid, hit, billers=6, pre=2.0, post=6.0, stock=100000):
    pid = inst.new_product(cid, name, [("DR", stock, 60)])
    before = inst.sql("SELECT count(*) FROM sales WHERE client_id=%s", (cid,))[0][0]
    s = Stream(inst, pid, billers, name.split()[0].lower())
    s.start()
    time.sleep(pre)
    ok_before = sum(1 for v in s.done.values() if v == 200)
    t0 = time.monotonic()
    hit()
    inst.wait_healthy(240)
    recover = time.monotonic() - t0
    time.sleep(post)
    s.finish()
    made = inst.sql("SELECT count(*) FROM sales WHERE client_id=%s", (cid,))[0][0] - before
    ok = sum(1 for v in s.done.values() if v == 200)
    a = audit(inst, cid)
    v = list(a["violations"])
    if made != ok:
        v.append(f"sales in the database ({made}) differ from bills the clients saw confirmed ({ok}): duplicates or lost confirmations")
    dupes = inst.sql("SELECT customer_name, count(*) FROM sales WHERE client_id=%s AND customer_name LIKE %s GROUP BY customer_name HAVING count(*)>1", (cid, name.split()[0].lower() + "-%"))
    if dupes:
        v.append(f"the same bill was saved twice: {dupes[:3]}")
    other = {k: x for k, x in s.done.items() if x != 200}
    if other:
        v.append(f"{len(other)} bills ended with a refusal instead of a sale: {list(other.items())[:3]}")
    return _result(name, {"bills_confirmed": ok, "confirmed_before_event": ok_before, "sales_in_db": made, "failed_attempts_during_outage": s.errors, "unknown_outcomes_checked_by_hand": s.unknown_checked,
                          "seconds_until_healthy_again": round(recover, 1)}, v)


def d1_service_killed(inst: Install, cid: int):
    def hit():
        inst.kill9()
        inst.start(240)
    return _drill("D1 service kill -9 while 6 PCs bill", inst, cid, hit)


def _pg_pid(inst: Install) -> int:
    return int(open(inst.paths.data / "pgdata" / "postmaster.pid").read().splitlines()[0])


def _wait_dead_or_zombie(inst: Install, pid: int, wait: float = 8.0) -> None:
    """A killed postmaster whose parent is gone can stay a ZOMBIE for a moment in a sandbox whose init does not reap at once; `pg_ctl status` then still says
    'running'. A real power cut leaves a stale pid file and NO process, so a zombie is treated as dead: its pid file is removed after `wait` seconds."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            state = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):
            return
        if state == "Z":
            break
        time.sleep(0.2)
    else:
        return
    try:
        (inst.paths.data / "pgdata" / "postmaster.pid").unlink()
    except FileNotFoundError:
        pass


def d2_postgres_stopped(inst: Install, cid: int):
    def hit():
        inst.manager().stop(mode="fast")                  # the service must notice and bring it back by itself
        t = time.monotonic()
        while time.monotonic() - t < 120 and not inst.manager().status().running:
            time.sleep(0.5)
    return _drill("D2 PostgreSQL stopped under the running service", inst, cid, hit)


def d3_postgres_killed(inst: Install, cid: int):
    def hit():
        os.kill(_pg_pid(inst), signal.SIGKILL)            # postmaster killed: crash recovery on the next start
        time.sleep(1)
    return _drill("D3 PostgreSQL kill -9 (crash recovery)", inst, cid, hit)


def d4_power_cut(inst: Install, cid: int):
    def hit():
        pid = _pg_pid(inst)
        inst.kill9()
        subprocess.run(["pkill", "-9", "-U", str(os.getuid()), "-x", "postgres"], check=False)      # everything dies at once, like a power cut
        _wait_dead_or_zombie(inst, pid)
        inst.start(240)
    return _drill("D4 power cut: service and PostgreSQL killed together", inst, cid, hit)


def d5_ip_change(inst: Install, cid: int):
    """DHCP gave the server PC another address: at the next start the service re-issues its certificate for the new address, the CA (what every
    client PC trusts) stays the same, and signed-in PCs keep working after the restart."""
    b = Biller(inst); b.login()
    pid = inst.new_product(cid, "D5 ip change", [("IP", 100, 60)])
    before = lan_cert.describe(inst.paths.tls)
    st1, _ = b.sell(pid)
    inst.stop()
    inst.env["MEDVERSE_LAN_IPS"] = "192.168.77.200"           # what the PC now reports as its address
    inst.start(240)
    after = lan_cert.describe(inst.paths.tls)
    st2, _ = b.sell(pid)
    v = list(audit(inst, cid)["violations"])
    if after["ca_sha256"] != before["ca_sha256"] or "192.168.77.200" not in after["ips"] or after["server_not_after"] == before["server_not_after"] and after["ips"] == before["ips"] \
            or (st1, st2) != (200, 200):
        v.append(f"CA kept {after['ca_sha256'] == before['ca_sha256']}, ips {before['ips']} -> {after['ips']}, sales before/after {st1}/{st2}")
    b.close()
    return _result("D5 server PC gets a new IP address", {"ca_kept": after["ca_sha256"] == before["ca_sha256"], "ips_before": before["ips"], "ips_after": after["ips"],
                                                           "billing_after": st2}, v)


CONCURRENCY = [s1_many_billers_fefo, s2_last_unit_race, s3_sales_vs_refunds, s4_purchase_vs_sale, s5_same_key_at_once, s6_double_click_everywhere, s7_sessions_under_load]
DRILLS = [d1_service_killed, d2_postgres_stopped, d3_postgres_killed, d4_power_cut, d5_ip_change]
