"""python -m scripts.lan_load [--out FILE] [--only S1,D2] [--home DIR]   (MEDVERSE_TEST_PG_BIN required; not as root)"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

from scripts.lan_load import scenarios as sc
from scripts.lan_load.harness import Install


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="lan_load_results.json")
    ap.add_argument("--only", default="")
    ap.add_argument("--home", default="")
    a = ap.parse_args(argv)
    pg_bin = os.environ.get("MEDVERSE_TEST_PG_BIN", "").strip()
    if not pg_bin:
        print("Set MEDVERSE_TEST_PG_BIN to a PostgreSQL 16 bin folder.", file=sys.stderr)
        return 2
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("PostgreSQL refuses to run as root: use a normal user.", file=sys.stderr)
        return 2
    root = Path(a.home) if a.home else Path(tempfile.mkdtemp(prefix="medverse_lan_load_"))
    inst = Install(root / "home", pg_bin)
    results = []
    want = [x.strip().upper() for x in a.only.split(",") if x.strip()]
    try:
        inst.start(300)
        cid = inst.seed()
        for fn in sc.CONCURRENCY + sc.DRILLS:
            tag = fn.__name__.split("_")[0].upper()
            if want and tag not in want:
                continue
            t0 = time.monotonic()
            try:
                r = fn(inst, cid)
            except Exception as exc:                       # a drill that crashes is a finding, not a skipped test
                r = {"name": fn.__name__, "ok": False, "numbers": {}, "violations": [f"drill crashed: {type(exc).__name__}: {exc}"], "notes": traceback.format_exc()[-800:]}
            r["seconds"] = round(time.monotonic() - t0, 1)
            results.append(r)
            print(("PASS " if r["ok"] else "FAIL ") + r["name"], r["numbers"], r["violations"] or "", flush=True)
    finally:
        inst.stop()
        inst.cleanup()
    Path(a.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    if not a.home:
        shutil.rmtree(root, ignore_errors=True)
    bad = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(bad)} passed, {len(bad)} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
