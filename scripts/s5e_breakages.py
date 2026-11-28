#!/usr/bin/env python3
"""S5e deliberate breakages: each edit below breaks S5e code on a COPY of the repo; the tests that guard it must fail. Usage (from the repo root): python scripts/s5e_breakages.py <COPY of the repo, never the real one>
It edits files of the copy it is given and restores each one. Needs the project test requirements installed and Node for the frontend case."""
import json, shutil, subprocess, sys, time
from pathlib import Path
R = Path(sys.argv[1]); PY = sys.executable
B, S, F = R / "backend", R / "sync-server", R / "frontend"
OPS, KILL, CRASH, API = "tests/test_sync_s5e_ops.py", "tests/test_sync_s5e_kill.py", "tests/test_sync_s5e_crash.py", "tests/test_sync_s5d_api.py"
M = [  # (name, file, old, new, cwd, tests)
 ("agent: no lock around the cycle", B/"app/sync/agent.py", "        with self.lock:\n            if self.blocked():\n                return {\"blocked\": self.blocked()}", "        if True:\n            if self.blocked():\n                return {\"blocked\": self.blocked()}", B, [OPS, "-k", "never_run_a_cycle"]),
 ("pull: page committed before it is applied", B/"app/sync/agent.py", "            apply_mod.store_page(db, cid, body[\"events\"])\n", "            apply_mod.store_page(db, cid, body[\"events\"])\n            db.commit()\n", B, [CRASH, "-k", "crash_during_pull"]),
 ("maintenance: scheduler repairs counters (fix=True)", B/"app/sync/agent.py", "consistency.ledger_check(db, cid, fix=False)", "consistency.ledger_check(db, cid, fix=True)", B, [OPS, "-k", "maintenance_runs"]),
 ("maintenance: ignores the interval", B/"app/sync/agent.py", "        return (self.now() - datetime.fromisoformat(last)).total_seconds() >= gap", "        return True", B, [OPS, "-k", "maintenance_runs"]),
 ("conflict acknowledge does nothing", B/"app/sync/ops.py", "    c.resolved_at = datetime.now(timezone.utc)\n", "    pass\n", B, [OPS, "-k", "conflicts_list"]),
 ("retry releases events held for the merge", B/"app/sync/ops.py", "SyncInbox.status == \"failed\").values(status=\"received\"", "SyncInbox.status.in_((\"failed\", \"merge_hold\"))).values(status=\"received\"", B, [OPS, "-k", "failed_events"]),
 ("integrity: merged identities not counted", B/"app/sync/ops.py", "| set(alias.get(ENTITY_TABLES[t], []))", "", B, [OPS, "-k", "matches_after_a_normal"]),
 ("integrity: always says match", B/"app/sync/ops.py", "report[\"state\"] = \"match\" if not bad else (\"inconclusive\" if notes else \"mismatch\")", "report[\"state\"] = \"match\"", B, [OPS, "-k", "integrity"]),
 ("integrity: ignores the not-in-step caveat", B/"app/sync/ops.py", "(\"inconclusive\" if notes else \"mismatch\")", "\"mismatch\"", B, [OPS, "-k", "not_in_step"]),
 ("integrity: local counters never compared", B/"app/sync/ops.py", "        if wrong:\n            bad = True\n", "", B, [OPS, "-k", "wrong_counter or intact"]),
 ("onboarding: pairing code not passed to the server", B/"app/sync/onboarding.py", "            self.agent.pairing_code = read_pairing(self.pairing_file)", "            self.agent.pairing_code = None", B, [OPS, "-k", "pairing"]),
 ("agent: pairing code kept in memory after register", B/"app/sync/agent.py", "            self.pairing_code = None                         # the code lives in memory for this one call only", "            pass", B, [OPS, "-k", "pairing"]),
 ("route: /integrity open to everyone", B/"app/sync/factory.py", "def integrity_run(request: Request, user=Depends(require_owner)):", "def integrity_run(request: Request):", B, [API]),
 ("route: /now open to everyone", B/"app/sync/factory.py", "def sync_now(request: Request, user=Depends(require_owner)):", "def sync_now(request: Request):", B, [API]),
 ("server: pairing never checked", S/"sync_server/services/devices.py", "        pairing_svc.check(s, p.tenant_id, pairing_code, p.now)", "        pass", S, ["tests/test_s5e_server.py", "-k", "code or pairing"]),
 ("server: lockout never triggers", S/"sync_server/services/pairing.py", "MAX_FAILURES, WINDOW = 10,", "MAX_FAILURES, WINDOW = 10**9,", S, ["tests/test_s5e_server.py", "-k", "lock"]),
 ("server: the presented wrong code is audited", S/"sync_server/routers/device_api.py", "p.now, exc.code)", "p.now, exc.code + \":\" + (body.pairing_code or \"\"))", S, ["tests/test_s5e_server.py", "-k", "never_returned_or_logged"]),
 ("server: deleted masters still counted", S/"sync_server/services/integrity.py", ".where(Event.tenant_id == tenant_id, Event.event_type.notlike(\"%.deleted\"))", ".where(Event.tenant_id == tenant_id)", S, ["tests/test_s5e_server.py", "-k", "integrity_summary"]),
 ("server: movements not de-duplicated", S/"sync_server/services/integrity.py", "            if mu and mu not in out:\n                out[mu] = (", "            if mu:\n                out[mu + str(len(out))] = (", S, ["tests/test_s5e_server.py", "-k", "integrity_summary"]),
 ("server: integrity not rate-limited", S/"sync_server/routers/device_api.py", "    if ctx.limiter is not None:                                       # the scan", "    if False:                                       # the scan", S, ["tests/test_s5e_server.py", "-k", "rate_limited"]),
 ("server: device never silent", S/"sync_server/services/device_status.py", "SILENT_AFTER = timedelta(minutes=10)", "SILENT_AFTER = timedelta(days=9999)", S, ["tests/test_s5e_server.py", "-k", "health_levels"]),
 ("server: device view leaks licence ids", S/"sync_server/services/device_status.py", "item[\"this_device\"] = ", "item.update(licence_device_id=str(d.licence_device_id)); item[\"this_device\"] = ", S, ["tests/test_s5e_server.py", "-k", "health_levels"]),
 ("frontend: conflicts shown before a block", F/"src/lib/sync.ts", "  if (s.blocked) return", "  if (s.conflicts_open > 0 && s.blocked !== 'x') return { level: \"warning\", headline: \"Edits to look at\", detail: \"x\" };\n  if (s.blocked) return", F, ["node"]),
 ("frontend: a merge can be approved in any state", F/"src/lib/sync.ts", "return m.state === \"reported\";", "return true;", F, ["node"]),
]
results = []
for name, path, old, new, cwd, tests in M:
    src = open(path, encoding="utf-8", newline="").read()
    if src.count(old) != 1:
        results.append((name, "MUTATION NOT APPLICABLE (%d matches)" % src.count(old))); print(results[-1]); continue
    open(path, "w", encoding="utf-8", newline="").write(src.replace(old, new))
    try:
        if tests == ["node"]:
            r = subprocess.run(["node", "--test", "tests/sync_logic.test.mjs"], cwd=cwd, capture_output=True, text=True, timeout=120)
        else:
            r = subprocess.run([PY, "-m", "pytest", *tests, "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-W", "ignore", "-x"], cwd=cwd, capture_output=True, text=True, timeout=900)
        caught = r.returncode != 0
        results.append((name, "CAUGHT" if caught else "NOT CAUGHT (tests still pass)"))
    finally:
        open(path, "w", encoding="utf-8", newline="").write(src)
    print(results[-1], flush=True)
caught = sum(1 for _, r in results if r == "CAUGHT")
print(f"\n{caught} of {len(results)} deliberate breakages were caught by the tests")
json.dump(results, open(R.parent / "s5e_breakage_results.json", "w"), indent=1)
