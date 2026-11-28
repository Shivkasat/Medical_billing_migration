#!/usr/bin/env python3
"""S6b deliberate breakages (updater + the backend 'safe to update' gate) on a COPY of the repo; the tests that guard each rule must fail.
Usage (from the repo root): python scripts/s6b_breakages.py <COPY of the repo, never the real one> [--check]
--check only verifies that every edit applies exactly once. Resumable: results go to <copy>/../s6b_breakage_results.json."""
import json, subprocess, sys
from pathlib import Path
R = Path(sys.argv[1]); CHECK = "--check" in sys.argv; PY = sys.executable
U, B = R / "updater", R / "backend"
F, N, AU, ST, PO = (U / "medverse_updater" / x for x in ("flow.py", "net.py", "authenticode.py", "state.py", "ports.py"))
VF = U / "medverse_updater" / "verify.py"
G = B / "app" / "desktop" / "update_gate.py"
MS = B / "app" / "desktop" / "medverse_service.py"
EQ = " [EQUIVALENT MUTANT: %s]"
UT = (U, ["tests"])
GT = (B, ["tests/test_update_gate.py", "tests/test_service_db_passthrough.py"])
M = [  # (name, file, old, new, (cwd, pytest args))
 ("flow: manifest signature not verified", F, "payload = V.verify_manifest_document(raw, self.cfg.keys, expected_channel=self.cfg.channel)", "payload = json.loads(raw)['payload']", UT),
 ("flow: channel not enforced", F, "payload = V.verify_manifest_document(raw, self.cfg.keys, expected_channel=self.cfg.channel)", "payload = V.verify_manifest_document(raw, self.cfg.keys)", UT),
 ("flow: downgrade check removed", F, "decision = V.check_update(payload, inst[\"version\"])", "decision = 'update_available'", UT),
 ("flow: installer hash not verified", F, "V.verify_installer_bytes(dest, payload)", "pass", UT),
 ("flow: bad download kept on disk", F, "            dest.unlink(missing_ok=True)                  # never keep a file that failed its hash\n", "", UT),
 ("flow: Authenticode not checked", F, "self.p.authenticode.verify(str(dest))", "pass", UT),
 ("flow: refused-signature file kept", F, "            dest.unlink(missing_ok=True)\n            raise UpdateAbort(\"failed_no_change\", \"authenticode\"", "            raise UpdateAbort(\"failed_no_change\", \"authenticode\"", UT),
 ("flow: 'safe to update' answer ignored", F, "if ans.get(\"safe\") is True and (self.confirm_cb is None or self.confirm_cb()):", "if True:", UT),
 ("flow: silent safe endpoint treated as safe", F, "            if ans is None:\n                raise UpdateAbort(\"deferred\", \"safe_unknown\"", "            if False:\n                raise UpdateAbort(\"deferred\", \"safe_unknown\"", UT),
 ("flow: person's 'not yet' ignored", F, "if ans.get(\"safe\") is True and (self.confirm_cb is None or self.confirm_cb()):\n                return", "if ans.get(\"safe\") is True:\n                return", UT),
 ("flow: backup not made before the installer", F, "            backup = self.p.backup.create()\n            self.p.backup.verify(backup)", "            backup = 'none'", UT),
 ("flow: backup not verified", F, "            self.p.backup.verify(backup)\n", "", UT),
 ("flow: old program folder not kept", F, "            shutil.copytree(app, snap, symlinks=True)\n            if _tree_size(snap) != size:", "            snap.mkdir(parents=True, exist_ok=True)\n            if False:", UT),
 ("flow: installer exit code ignored", F, "            if code != 0:\n                raise RuntimeError(f\"installer exit code {code}\")", "            if False:\n                raise RuntimeError(f\"installer exit code {code}\")", UT),
 ("flow: health check not waited for", F, "            ok, why = self._wait_healthy(payload[\"version\"], payload[\"db_schema_revision\"])\n            if not ok:", "            ok, why = True, ''\n            if not ok:", UT),
 ("flow: migration (database revision) not compared", F, "if same and (revision is None or rev == revision):", "if same:", UT),
 ("flow: running version not compared", F, "if same and (revision is None or rev == revision):", "if (revision is None or rev == revision):", UT),
 ("flow: no roll back after a failure", F, "            self._rollback(res, inst, backup, snap, reason=str(exc)[:200])\n            return", "            raise", UT),
 ("flow: database not restored on roll back", F, "            self.p.backup.restore(backup)\n            self.p.service.start()", "            self.p.service.start()", UT),
 ("flow: program folder not restored on roll back", F, "            shutil.copytree(snap, app, symlinks=True)", "            pass", UT),
 ("flow: service not stopped before roll back", F, "            self.p.service.stop()\n            failed =", "            failed =", UT),
 ("flow: rolled-back version not health-checked", F, "            ok, why = self._wait_healthy(inst[\"version\"], self.pre_revision)\n            if not ok:\n                raise RuntimeError(why)", "            pass", UT),
 ("flow: failed roll back reported as rolled back", F, "res.update(state=\"rollback_failed\", rolled_back=False,", "res.update(state=\"rolled_back\", rolled_back=True,", UT),
 ("flow: database newer than release accepted", F, "if a is not None and b is not None and a > b:", "if False:", UT),
 ("flow: no lock against a second updater", F, "            with state.UpdateLock(self.cfg.updates / state.LOCK_NAME):", "            with __import__('contextlib').nullcontext():", UT),
 ("flow: disk space not checked for the old program copy", F, "if self.p.disk_free(self.cfg.updates) < size * self.cfg.min_free_factor:", "if False:", UT),
 ("flow: snapshot size not compared" + EQ % "the copy is made by shutil.copytree, which fails by itself on a short copy; the size check is a second guard", F, "if _tree_size(snap) != size:", "if False:", UT),
 ("net: plain http allowed anywhere", N, "    if u.scheme == \"http\" and u.hostname in _LOOPBACK:", "    if u.scheme == \"http\":", UT),
 ("net: a full 200 body appended to a partial file", N, "            if have and status != 206:", "            if False:", UT),
 ("net: more bytes than the manifest says accepted", N, "                    if total > expected_size:", "                    if False:", UT),
 ("net: short download renamed to the final name", N, "    if part.stat().st_size != expected_size:", "    if False:", UT),
 ("net: no Range header on resume", N, "headers = {\"Range\": f\"bytes={have}-\"} if have else {}", "headers = {}", UT),
 ("net: oversized installer size in the manifest accepted", N, "if not (0 < expected_size <= MAX_INSTALLER_BYTES):", "if False:", UT),
 ("authenticode: any valid signature trusted (no pin)", AU, "    if str(doc.get(\"Thumbprint\", \"\")).upper() not in pins:", "    if False:", UT),
 ("authenticode: empty pin list accepted" + EQ % "the next rule (thumbprint must be in the pin set) refuses the same input; only the message differs", AU, "    if not pins:", "    if False:", UT),
 ("authenticode: status not 'Valid'", AU, "    if doc.get(\"Status\") != \"Valid\":", "    if False:", UT),
 ("authenticode: path put into the command line", AU, "env = dict(os.environ, MEDVERSE_VERIFY_PATH=str(path))", "env = dict(os.environ); self.command = lambda: ['powershell', '-Command', PS_SCRIPT + str(path)]", UT),
 ("state: stale lock never taken over", ST, "                if age < STALE_LOCK_SECONDS:", "                if True:", UT),
 ("ports: silent switch /UPGRADE dropped", PO, 'ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPGRADE"]', 'ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]', UT),
 ("ports: restore without --replace-live", PO, '"--replace-live", "--yes"', '"--yes"', UT),
 ("ports: restore does not start PostgreSQL first", PO, '        self._db("start")\n        try:', '        try:', UT),
 ("ports: PostgreSQL left running after the restore", PO, '                self._db("stop")', '                pass', UT),
 ("verify copy drifts from the release tool's file", VF, "if payload[\"fake\"] is not False and not allow_fake:", "if False:", UT),
 ("gate: in-flight requests not counted", G, "            self.tracker.begin()\n            try:", "            try:", GT),
 ("gate: recent write grace removed", G, "    elif since is not None and since < GRACE_SECONDS:", "    elif False:", GT),
 ("gate: sync cycle ignored", G, "        if agent.lock.acquire(blocking=False):      # free: no cycle is running", "        if True:", GT),
 ("gate: a LAN client may ask", G, "    if not is_loopback(request):", "    if False:", GT),
 ("gate: update endpoints counted as work", G, "and not scope.get(\"path\", \"\").startswith(\"/api/update/\")", "", GT),
 ("gate: last result open to every user", G, "def update_last_result(user=Depends(require_owner)):", "def update_last_result():", GT),
 ("gate: last result returns every field of the file", G, "return {k: data.get(k) for k in keys if k in data}", "return data", GT),
 ("service exe: db command not forwarded", MS, "        return cli.main(args.db_args)", "        return 0", GT),
]
RES = R.parent / "s6b_breakage_results.json"
results = [tuple(x) for x in json.load(open(RES))] if (RES.exists() and not CHECK) else []
done = {n for n, r in results if not r.startswith("MUTATION NOT")}
for name, path, old, new, (cwd, tests) in M:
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
        r = subprocess.run([PY, "-m", "pytest", *tests, "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-W", "ignore", "-x"], cwd=cwd, capture_output=True, text=True, timeout=250)
        results.append((name, "CAUGHT" if r.returncode != 0 else "NOT CAUGHT (tests still pass)"))
    except subprocess.TimeoutExpired:
        results.append((name, "TIMEOUT (check by hand)"))
    finally:
        open(path, "w", encoding="utf-8", newline="").write(src)
    print(results[-1], flush=True)
    json.dump(results, open(RES, "w"), indent=1)
if not CHECK:
    json.dump(results, open(RES, "w"), indent=1)
    print("CAUGHT %d / %d; not caught: %s" % (sum(1 for _, r in results if r == "CAUGHT"), len(results), [n for n, r in results if r != "CAUGHT"]))
