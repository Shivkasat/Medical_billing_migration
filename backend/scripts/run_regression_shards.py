"""Run the entire backend suite in isolated processes, keeping each file together.

Uses the normal conftest's in-memory database, production password hashing, and
unique per-process temporary directories. Requires no pytest parallel plugin.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


def run(work: Path, workers: int, backlog: int = 20000) -> int:
    backend = Path(__file__).resolve().parents[1]
    work = work.resolve()
    if work.exists() and any(work.iterdir()):
        raise RuntimeError("Use a new empty evidence directory")
    work.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ, S5F_BACKLOG=str(backlog))
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=backend, capture_output=True, text=True, env=environment,
    )
    (work / "collection.log").write_text(collected.stdout + collected.stderr, encoding="utf-8")
    if collected.returncode:
        raise RuntimeError("Collection failed; see collection.log")
    counts: dict[str, int] = {}
    for line in collected.stdout.splitlines():
        if line.startswith("tests/") and "::" in line:
            filename = line.split("::", 1)[0]
            counts[filename] = counts.get(filename, 0) + 1
    if not counts:
        raise RuntimeError("No backend test files collected")
    groups: list[list[str]] = [[] for _ in range(workers)]
    loads = [0] * workers
    for filename, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])):
        index = min(range(workers), key=lambda index: loads[index])
        groups[index].append(filename)
        loads[index] += count
    manifest = {"collected": sum(counts.values()), "workers": workers, "sync_backlog_events": backlog,
                "groups": [{"files": sorted(group), "collected": loads[index]} for index, group in enumerate(groups)]}
    (work / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Collected {manifest['collected']} tests; {workers} isolated file groups: {loads}", flush=True)

    def shard(index: int):
        label = f"shard-{index + 1}"
        args = [sys.executable, "-m", "pytest", *sorted(groups[index]), "-q", "-p", "no:cacheprovider",
                "--tb=short", "-ra", "--durations=10", "--basetemp", str(work / (label + "-tmp")),
                "--junitxml", str(work / (label + ".xml"))]
        with (work / (label + ".log")).open("w", encoding="utf-8") as log:
            result = subprocess.run(args, cwd=backend, stdout=log, stderr=subprocess.STDOUT, env=environment)
        print(f"{label} exit {result.returncode}", flush=True)
        return {"shard": label, "exit_code": result.returncode}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(shard, range(workers)))
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for result in results:
        report = work / (result["shard"] + ".xml")
        if not report.exists():
            result["missing_junit"] = True
            continue
        for suite in ET.parse(report).getroot().iter("testsuite"):
            for key in totals:
                totals[key] += int(suite.get(key, "0"))
    summary = {"collected": manifest["collected"], "results": results, "totals": totals,
               "ok": all(result["exit_code"] == 0 for result in results) and totals["tests"] == manifest["collected"]}
    (work / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary), flush=True)
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--backlog", type=int, default=20000, help="Sync stress-event count; recorded in manifest (default: 20000)")
    options = parser.parse_args()
    if options.backlog < 1:
        parser.error("--backlog must be positive")
    raise SystemExit(run(options.work, options.workers, options.backlog))
