#!/usr/bin/env python3
"""S5f deliberate breakages: each edit below breaks S5f code (the four fixes) or code the S5f scenarios guard, or the simulator's own contract, on a COPY of the repo; the tests that guard it must fail.
Usage (from the repo root): python scripts/s5f_breakages.py <COPY of the repo, never the real one> [--check]
--check only verifies that every edit applies exactly once (no tests are run). Edits the copy it is given and restores each file. SQLite only (fast); needs the backend test requirements."""
import json, subprocess, sys
from pathlib import Path
R = Path(sys.argv[1]); CHECK = "--check" in sys.argv; PY = sys.executable
B, S = R / "backend", R / "sync-server"
REG, SIM, SELF = "tests/test_sync_s5f_regressions.py", "tests/test_sync_s5f_simulator.py", "tests/test_sync_s5f_contract_selfcheck.py"
OPS, APPLY, AGENT, SIMH = B / "app/sync/ops.py", B / "app/sync/apply.py", B / "app/sync/agent.py", B / "tests/sync_sim.py"
M = [  # (name, file, old, new, cwd, pytest args)
 # --- B1: integrity and merged identities
 ("B1 integrity: aliases not folded into the cloud sums", OPS, "            cloud_sums = fold_aliases(cloud_sums, product_alias)", "            pass", B, [REG, "-k", "b1 and sqlite"]),
 ("B1 integrity: fold ignores the alias map", OPS, "        k = alias.get(pu, pu)\n", "        k = pu\n", B, [REG, "-k", "b1 and sqlite"]),
 ("B1 integrity: a real ledger difference is hidden once aliases exist", OPS, "            if not diffs and report[\"ledger\"][\"movements_match\"] and not truncated:", "            if True:", B, [REG, "-k", "b1 and sqlite"]),
 # --- B2: negative stock
 ("B2 negative stock: not reported", APPLY, "                self.conflict(\"products\", puid, \"stock_qty\", old, new, \"negative_stock\")\n", "                pass\n", B, [REG, "-k", "b2 and sqlite"]),
 ("B2 negative stock: reported on EVERY recompute while negative", APPLY, "            if new < 0 <= old:", "            if new < 0:", B, [REG, SIM, "-k", "(b2 or s5f_4) and sqlite"]),
 ("B2 negative stock: clamped to zero", APPLY, "stock_qty=int(by_product.get(pid) or 0)).execution_options", "stock_qty=max(0, int(by_product.get(pid) or 0))).execution_options", B, [SIM, "-k", "s5f_4 and sqlite"]),
 # --- B3: a clock far ahead
 ("B3 clock: local stamp never suspect", APPLY, "        return bool(self.received_at and l_at and (l_at - self.received_at).total_seconds() > CLOCK_LIMIT_SECONDS)", "        return False", B, [REG, "-k", "b3 and sqlite"]),
 ("B3 clock: v2 merge ignores the local-stamp rule", APPLY, "        if self._local_stamp_suspect(l_at):\n            return True", "        if False:\n            return True", B, [REG, "-k", "b3 and sqlite"]),
 ("B3 clock: legacy (v1) update ignores the local-stamp rule", APPLY, "        if self._local_stamp_suspect(l_at):\n            remote_newer = True", "        if False:\n            remote_newer = True", B, ["tests/test_sync_s5f_clock_v1.py", "-k", "sqlite"]),
 ("B3 clock: ANY local stamp later than the event's receipt counts as suspect (limit 0 instead of 24 h)", APPLY, "(l_at - self.received_at).total_seconds() > CLOCK_LIMIT_SECONDS)", "(l_at - self.received_at).total_seconds() > 0)", B, [SIM, REG, "-k", "(s5f_5 or s5f_10 or b3) and sqlite"]),
 ("B3 clock: a stamp in the PAST counts as suspect too [EQUIVALENT MUTANT: a past local stamp loses anyway, no outcome can change]", APPLY, "(l_at - self.received_at).total_seconds() > CLOCK_LIMIT_SECONDS)", "abs((l_at - self.received_at).total_seconds()) > CLOCK_LIMIT_SECONDS)", B, [SIM, REG, "-k", "(s5f_5 or s5f_10 or b3) and sqlite"]),
 # --- B4: maintenance after a clock set back
 ("B4 maintenance: a last run in the future still blocks", AGENT, "        return elapsed >= gap or elapsed < -CLOCK_SET_BACK_TOLERANCE_SECONDS", "        return elapsed >= gap", B, [REG, SIM, "-k", "(b4 or maintenance) and sqlite"]),
 ("B4 maintenance: no tolerance (NTP jitter makes it run in a loop)", AGENT, "CLOCK_SET_BACK_TOLERANCE_SECONDS = 300", "CLOCK_SET_BACK_TOLERANCE_SECONDS = 0", B, [REG, "-k", "b4 and sqlite"]),
 ("B4 maintenance: 24 h interval ignored", AGENT, "        return elapsed >= gap or elapsed < -CLOCK_SET_BACK_TOLERANCE_SECONDS", "        return True", B, [REG, SIM, "-k", "(b4 or maintenance) and sqlite"]),
 # --- code the scenarios guard
 ("server: a duplicate batch is rejected instead of acknowledged", S / "sync_server/services/events.py", "            if known == h:\n", "            if False:\n", B, [SIM, "-k", "s5f_2 and sqlite"]),
 ("apply: the same movement applied twice", APPLY, "            if mu in known:\n", "            if False:\n", B, ["tests/test_sync_s5d_conflicts.py", "-k", "same_movement and sqlite"]),
 ("server: the pull is not limited to the tenant", S / "sync_server/services/events.py", "    q = select(Event).where(Event.tenant_id == p.tenant_id, Event.seq > after, Event.seq <= last)", "    q = select(Event).where(Event.seq > after + 0)", B, [SIM, "-k", "s5f_8 and sqlite"]),
 ("apply: the same medicine on two devices is not merged", APPLY, "            if twin is not None and twin.sync_uuid != remote_uuid:", "            if False:", B, [SIM, "-k", "s5f_6 and sqlite"]),
 # --- the simulator's own contract (the five assertions) must notice each corruption
 ("contract: no equality check between devices", SIMH, "        assert not diff, f\"{scenario}: {desks[0].name} and {d.name} hold different data in {diff}\"", "        pass", B, [SELF, "-k", "sqlite"]),
 ("contract: independent ledger recomputation switched off", SIMH, "        assert not bad, f\"{scenario}: ledger sum != counters on {d.name}: {bad}\"", "        pass", B, [SELF, "-k", "sqlite"]),
 ("contract: unpushed events not checked", SIMH, "            assert db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).count() == 0, f\"{scenario}: unpushed events on {d.name}\"", "            pass", B, [SELF, "-k", "sqlite"]),
 ("contract: the server log is not compared with what the devices wrote", SIMH, "    assert {str(u) for u in ev} == set(written), ", "    assert True or {str(u) for u in ev} == set(written), ", B, [SELF, "-k", "sqlite"]),
 ("contract: integrity_check verdict ignored", SIMH, "        assert r[\"state\"] == \"match\", f\"{scenario}: integrity on", "        assert True or r[\"state\"] == \"match\", f\"{scenario}: integrity on", B, [SELF, "-k", "sqlite"]),
]
RES = R.parent / "s5f_breakage_results.json"
results = [tuple(x) for x in json.load(open(RES))] if (RES.exists() and not CHECK) else []      # resumable: a sandbox restart kills background runs; finished mutations are skipped
done = {n for n, r in results if not r.startswith("MUTATION NOT")}
for name, path, old, new, cwd, tests in M:
    if name in done:
        continue
    src = open(path, encoding="utf-8", newline="").read()
    n = src.count(old)
    if n != 1:
        results.append((name, "MUTATION NOT APPLICABLE (%d matches)" % n)); print(results[-1], flush=True); continue
    if CHECK:
        results.append((name, "applies once")); print(results[-1], flush=True); continue
    open(path, "w", encoding="utf-8", newline="").write(src.replace(old, new))
    try:
        r = subprocess.run([PY, "-m", "pytest", *tests, "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-W", "ignore", "-x"], cwd=cwd, capture_output=True, text=True, timeout=1500)
        results.append((name, "CAUGHT" if r.returncode != 0 else "NOT CAUGHT (tests still pass)"))
    except subprocess.TimeoutExpired:
        results.append((name, "TIMEOUT (counted as caught only if a test hung because of the breakage; check by hand)"))
    finally:
        open(path, "w", encoding="utf-8", newline="").write(src)
    print(results[-1], flush=True)
    if not CHECK:
        json.dump(results, open(RES, "w"), indent=1)
caught = sum(1 for _, r in results if r == "CAUGHT")
print(f"\n{caught} of {len(results)} deliberate breakages were caught by the tests" if not CHECK else f"\n{sum(1 for _, r in results if r == 'applies once')} of {len(results)} edits apply exactly once")
