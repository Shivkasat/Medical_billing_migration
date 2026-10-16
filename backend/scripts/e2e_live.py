"""
Step 10c - run the end-to-end flows (scripts/e2e_flows.py) against a RUNNING server over real HTTP.

    # terminal 1 (repo root):  .\run_offline.ps1          # or: cd backend ; uvicorn app.main:app --port 8000
    # terminal 2:              cd backend
    python -m scripts.e2e_live --url http://localhost:8000 --admin <super-admin-username>
    (password: --password, or env E2E_ADMIN_PASSWORD, or it asks)

WARNING - this WRITES to the database the server uses: every run creates ~12 shops and ~8 sales executives named
"<label>-<random 6 hex>" (and a few products / suppliers). The API has no way to delete them (client delete is blocked
by the K34 foreign-key finding on Postgres). Use a development / staging database, not a customer's.

Cookies: with APP_ENV=production the session cookies are `Secure`, so over plain http:// they are not stored and
the very first check fails with a hint. Run the server with APP_ENV=development (or put https in front) - see K37.
Logins are rate limited (10 / minute / IP); a 429 makes the script wait 61 s and retry, so a first run can be slow.
Exit code 0 = all flows passed, 1 = a flow failed, 2 = server not reachable / bad arguments.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
import traceback

import httpx

from scripts import e2e_flows as flows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--admin", required=True, help="Super Admin username")
    ap.add_argument("--password", default=None)
    ap.add_argument("--only", default=None, help="run only flows whose name contains this text")
    args = ap.parse_args(argv)
    password = args.password or os.environ.get("E2E_ADMIN_PASSWORD") or getpass.getpass("Super Admin password: ")

    clients: list = []

    def new_client():
        c = httpx.Client(base_url=args.url.rstrip("/"), timeout=30)
        clients.append(c)
        return c

    try:
        h = new_client().get("/healthz")
    except httpx.HTTPError as exc:
        print(f"Server not reachable at {args.url}: {exc}")
        return 2
    if h.status_code != 200:
        print(f"{args.url}/healthz answered HTTP {h.status_code}: {h.text[:200]}")
        return 2

    world = flows.World(new_client=new_client, admin_user=args.admin, admin_pass=password, wait_on_429=True)
    todo = [f for f in flows.ALL_FLOWS if not args.only or args.only in f.__name__]
    print(f"Server {args.url} OK - tag {world.tag} - {len(todo)} flow(s)\n")
    failed = 0
    started = time.time()
    try:
        for flow in todo:
            t0 = time.time()
            try:
                flow(world)
                print(f"PASS  {flow.__name__}  ({time.time() - t0:.1f}s)")
            except AssertionError as exc:
                failed += 1
                print(f"FAIL  {flow.__name__}\n      {exc}")
            except Exception:                         # noqa: BLE001 - report, keep going
                failed += 1
                print(f"ERROR {flow.__name__}\n{traceback.format_exc()}")
    finally:
        for c in clients:
            c.close()
    print(f"\n{len(todo) - failed} passed, {failed} failed in {time.time() - started:.0f}s. "
          f"Test data left behind: shops / executives whose name ends with -{world.tag}.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
