"""
Manual concurrency check for website orders. Needs a running server on PostgreSQL (SQLite serialises writes, so it proves nothing).
  1. python -m scripts.seed_storefront_demo   (and run backend + frontend)
  2. set the stock of one product of shop1 to 5 (Inventory screen)
  3. python -m scripts.storefront_concurrency_check <product_id> [base_url=http://127.0.0.1:8000] [host=shop1.lvh.me]
Fires 12 parallel orders of qty 1 (own idempotency key each), then 6 parallel retries of ONE key (total stays under the 20 orders/hour/IP limit).
Expected: exactly 5 orders created (the other 7 get 409), and all retries return the same order number.
"""
import json
import sys
import threading
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar


def make_opener(base, host):
    jar = CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(urllib.request.Request(f"{base}/healthz", headers={"Host": host})).read()   # sets the CSRF cookie
    token = next((c.value for c in jar if c.name.lower().startswith("csrf") or "csrf" in c.name.lower()), "")
    return op, token


def post(op, token, base, host, body):
    req = urllib.request.Request(f"{base}/api/storefront/public/orders", data=json.dumps(body).encode(), method="POST",
                                 headers={"Host": host, "Content-Type": "application/json", "X-CSRF-Token": token})
    try:
        return json.loads(op.open(req).read())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()[:120], "status": e.code}


def order(pid, k):
    return {"idempotency_key": k, "items": [{"product_id": pid, "quantity": 1}], "fulfilment_type": "pickup", "customer_name": "Load Test",
            "customer_phone": "9876543210", "delivery_address": "", "delivery_pincode": "", "notes": "", "rx_acknowledged": False}


def main():
    pid = int(sys.argv[1]); base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000"; host = sys.argv[3] if len(sys.argv) > 3 else "shop1.lvh.me"
    results, lock = [], threading.Lock()

    def run(body):
        op, tok = make_opener(base, host)
        r = post(op, tok, base, host, body)
        with lock:
            results.append(r)

    ts = [threading.Thread(target=run, args=(order(pid, uuid.uuid4().hex),)) for _ in range(12)]
    [t.start() for t in ts]; [t.join() for t in ts]
    ok = [r for r in results if r.get("created")]
    print(f"parallel orders: created={len(ok)} rejected={len(results) - len(ok)}  (note: the order endpoint is rate limited to 20/hour per IP)")
    results.clear()
    same = order(pid, uuid.uuid4().hex)
    ts = [threading.Thread(target=run, args=(same,)) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    print("retries of one key -> distinct order numbers:", {r.get("order_number") for r in results})


if __name__ == "__main__":
    main()
