"""S5d deliberate breakages: copy the code to a scratch folder, break ONE thing at a time, run the tests that should notice, and report caught / survived.
Usage:  python scripts/s5d_breakages.py --python <venv python> [--out report.json]   (run from backend/; the copy never touches the real files)"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
B, S = "backend/", "sync-server/"
ONB = "tests/test_sync_s5d_onboarding.py"
REC = "tests/test_sync_s5d_recovery.py"
CON = "tests/test_sync_s5d_consistency.py"
CFL = "tests/test_sync_s5d_conflicts.py"
NUM = "tests/test_sync_s5d_numbering.py"
SRV = "tests/test_s5d_server.py"

# (id, what is broken, file, old, new, tests, cwd)
BREAKS = [
    ("number-changed-after-issue", "a received bill's printed number is replaced by the internal key (with the ~marker of a clash)", B + "app/sync/apply.py", 'vals["display_invoice_no"] = printed', 'vals["display_invoice_no"] = vals["invoice_no"]', [NUM, CFL], "backend"),
    ("stale-update-applied", "a stale edit always overwrites (base version / base values ignored)", B + "app/sync/apply.py", "take = _same(local, S.from_json_value(c, base_wire[key]))", "take = True", [CFL], "backend"),
    ("base-version-ignored", "the writing device sends a useless base (version 10^6, no old values)", B + "app/sync/capture.py", 'base_version=int(b["ver"]), base=base,', "base_version=10**6, base={},", [CFL], "backend"),
    ("duplicate-movement", "a movement that arrives twice is applied twice", B + "app/sync/apply.py", "            if mu in known:", "            if False:", [CFL, ONB], "backend"),
    ("onboarding-step-not-resumable", "the onboarding state is not saved", B + "app/sync/onboarding.py", 'capture.set_state(db, "onboarding_state", state)', "pass", [ONB], "backend"),
    ("void-turned-into-delete", "a deleted document is physically deleted again", B + "app/core/voiding.py", 'if not enabled() or not hasattr(obj, "voided_at"):', "if True:", [CFL], "backend"),
    ("own-event-recovery-skipped", "recovery does not ask for the device's own events", B + "app/sync/recovery.py", '"include_own": "true"', '"include_own": "false"', [REC], "backend"),
    ("merge-without-approval", "the merge runs on a report nobody approved", B + "app/sync/merge.py", 'row.state not in ("approved", "publishing")', 'row.state not in ("reported", "approved", "publishing")', [ONB], "backend"),
    ("prejoin-backup-skipped", "no backup before joining with data", B + "app/sync/onboarding.py", "if has and not done_backup:", "if False:", [ONB], "backend"),
    ("business-key-match-off", "products / suppliers are never matched by name", B + "app/sync/apply.py", "if table in NAME_KEYS:", "if False and table in NAME_KEYS:", [ONB], "backend"),
    ("stock-not-rebuilt-after-merge", "the counters are not rebuilt from the merged ledger", B + "app/sync/merge.py", "products = recompute_all(db, cid)", "products = 0", [ONB], "backend"),
    ("numbering-ignores-existing-sales", "the next number ignores the highest number that exists", B + "app/core/numbering.py", "highest_issued(db, client_id, code, day), (GAP_BASE", "0, (GAP_BASE", [NUM, REC], "backend"),
    ("healthy-device-flagged-as-restored", "restore detection uses >= instead of >", B + "app/sync/recovery.py", 'int(server) > local', 'int(server) >= local', [REC], "backend"),
    ("sweep-republishes-covered-masters", "the sweep ignores what already has an event", B + "app/sync/consistency.py", "                if o.sync_uuid in cov:\n                    continue\n                snapshot._add(db, client_id, own, \"sweep-master\"", "                snapshot._add(db, client_id, own, \"sweep-master\"", [CON], "backend"),
    ("backoff-ignored", "the agent calls the server again at once after a failure", B + "app/sync/agent.py", "if self.mono() < self._cool_until:", "if False:", [CON], "backend"),
    ("rate-limit-off", "the server never limits", S + "sync_server/ratelimit.py", "if self.dev_rate <= 0 and self.ten_rate <= 0:", "if True:", [SRV], "sync-server"),
    ("rebind-open-to-support", "the recovery endpoint is not owner-only", S + "sync_server/routers/ops_api.py", 'who = authenticate_ops(ctx, authorization, owner_only=True)\n    body = await read_json_limited(request, 4 * 1024)', 'who = authenticate_ops(ctx, authorization, owner_only=False)\n    body = await read_json_limited(request, 4 * 1024)', [SRV], "sync-server"),
    ("ledger-check-blind", "the ledger-vs-counters check never reports", B + "app/sync/consistency.py", "if int(p.stock_qty or 0) != int(by_p.get(p.id) or 0):", "if False:", [CON], "backend"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--out", default="")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="s5d_break_"))
    for d in ("backend", "sync-server"):
        shutil.copytree(REPO / d, work / d, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "node_modules", "*.db"))
    results = []
    for bid, what, rel, old, new, tests, cwd in BREAKS:
        if a.only and a.only != bid:
            continue
        f = work / rel
        src = f.read_text(encoding="utf-8")
        if old not in src:
            results.append({"id": bid, "what": what, "outcome": "NOT APPLIED (anchor text not found)"})
            continue
        f.write_text(src.replace(old, new, 1), encoding="utf-8")
        try:
            r = subprocess.run([a.python, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-x", "-k", "not pg", *tests], cwd=work / cwd, capture_output=True, text=True, timeout=1800)
            caught = r.returncode != 0
            first = next((ln for ln in r.stdout.splitlines() if ln.startswith("FAILED")), "")[:200]
            results.append({"id": bid, "what": what, "outcome": "CAUGHT" if caught else "SURVIVED", "first_failure": first})
        finally:
            f.write_text(src, encoding="utf-8")
        print(results[-1]["id"], results[-1]["outcome"], flush=True)
    n = sum(1 for r in results if r["outcome"] == "CAUGHT")
    summary = {"total": len(results), "caught": n, "survived": [r["id"] for r in results if r["outcome"] == "SURVIVED"], "not_applied": [r["id"] for r in results if r["outcome"].startswith("NOT")], "results": results}
    if a.out:
        Path(a.out).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    print(f"caught {n} of {len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
