#!/usr/bin/env python3
"""S6c deliberate breakages (packaged updater: self-replacement, updater.json writer, available.json, build target, release check, installer text, release pipeline)
on a COPY of the repo; the tests that guard each rule must fail.
Usage (from anywhere): python scripts/s6c_breakages.py <COPY of the repo, never the real one> [--check]
--check only verifies that every edit applies exactly once. Resumable: results go to <copy>/../s6c_breakage_results.json (copy it to docs/local-first/testing/evidence/).
Line endings: the repository uses CRLF; edits are written with \\n and converted when the file has CRLF."""
import json, subprocess, sys
from pathlib import Path
R = Path(sys.argv[1]); CHECK = "--check" in sys.argv; PY = sys.executable
U, B, REL, INS = R / "updater" / "medverse_updater", R / "backend", R / "release", R / "installer"
SC, MN, IC, ST, FL = (U / x for x in ("selfcopy.py", "__main__.py", "installcfg.py", "state.py", "flow.py"))
GATE = B / "app" / "desktop" / "update_gate.py"
STG, RCK, MAN = (B / "scripts" / "desktop_build" / x for x in ("stage.py", "release_check.py", "manifest.py"))
ISS, BLD = INS / "medverse.iss", INS / "build_installer.ps1"
RMAN, RBLD = REL / "medverse_release" / "manifest.py", REL / "medverse_release" / "build.py"
EQ = " [EQUIVALENT MUTANT: %s]"
UT = (R / "updater", ["tests"])
GT = (B, ["tests/test_update_available.py"])
BT = (B, ["tests/test_desktop_build_updater.py"])
IT = (B, ["tests/test_installer_updater_static.py"])
RT = (REL, ["tests"])
M = [  # (name, file, old, new, (cwd, pytest args))
 # ── self-replacement (selfcopy.py, __main__.py)
 ("selfcopy: a copy relaunches itself again (no loop guard)", SC, "    if from_runner:\n        return False\n", "", UT),
 ("selfcopy: never relaunch", SC, "    return is_within(Path(exe).parent, app_dir)", "    return False", UT),
 ("selfcopy: 'Medverse2' counted as inside 'Medverse' (string prefix)", SC, "        Path(os.path.realpath(path)).relative_to(Path(os.path.realpath(folder)))\n        return True\n", "        return str(os.path.realpath(path)).startswith(str(os.path.realpath(folder)))\n", UT),
 ("selfcopy: copy not compared with the original", SC, "        if _listing(dest) != _listing(src_dir):", "        if False:", UT),
 ("selfcopy: short copy left on disk", SC, "        shutil.rmtree(dest, ignore_errors=True)\n        raise RunnerError(f\"could not copy", "        raise RunnerError(f\"could not copy", UT),
 ("selfcopy: old copies never removed", SC, "    clean_old_runners(runner_root)\n", "", UT),
 ("selfcopy: stage 1 waits for the copy (keeps the program folder in use)", SC, "close_fds=True)\n    except OSError", "close_fds=True).wait()\n    except OSError", UT),
 ("selfcopy: the copy starts with the program folder as working folder", SC, "cwd=str(cwd), close_fds=True", "cwd=str(Path(__file__).parent), close_fds=True", UT),
 ("selfcopy: failed start leaves the copy behind", SC, "        shutil.rmtree(runner_dir, ignore_errors=True)\n        raise RunnerError(f\"could not start", "        raise RunnerError(f\"could not start", UT),
 ("selfcopy: no --from-runner for the copy", SC, "    return [*argv, \"--from-runner\"]", "    return list(argv)", UT),
 ("main: apply never relaunches", MN, "if a.command == \"apply\" and selfcopy.should_relaunch(", "if False and selfcopy.should_relaunch(", UT),
 ("main: the copy keeps its working folder", MN, "        os.chdir(cfg.updates if cfg.updates.is_dir() else cfg.home)", "        pass", UT),
 ("main: copy failure reported as success", MN, "        return _stage1_failed(cfg.home, f\"The updater could not start itself outside the program folder ({exc}). Nothing was changed.\", \"runner_failed\")", "        return 0", UT),
 ("main: copy failure not written to the result file", MN, "    write_result(home / \"updates\", res)\n    print(f\"failed_no_change", "    print(f\"failed_no_change", UT),
 ("main: a scheduled check also leaves a child behind", MN, "if a.command == \"apply\" and selfcopy.should_relaunch(", "if a.command in (\"apply\", \"check\") and selfcopy.should_relaunch(", UT),
 ("main: the copy is made inside the program folder", MN, "    runner_root = cfg.updates / selfcopy.RUNNER_DIR", "    runner_root = cfg.app_dir / selfcopy.RUNNER_DIR", UT),
 ("main: 'no' to 'install now?' installs anyway", MN, "Medverse will close for a few minutes. Type yes: \").strip().lower() != \"yes\":", "Medverse will close for a few minutes. Type yes: \").strip().lower() == \"never\":", UT),
 ("main: update passes --yes (skips 'is all work saved?')", MN, "    if a.yes:\n        out.append(\"--yes\")", "    out.append(\"--yes\")", UT),
 ("main: public keys taken from the working folder, not from the program", MN, "else selfcopy.own_exe().parent / KEYS_NAME", "else Path(KEYS_NAME)", UT),
 ("main: health timeout bounds removed", MN, "HEALTH_TIMEOUT_RANGE = (30.0, 1800.0)", "HEALTH_TIMEOUT_RANGE = (0.0, 1e12)", UT),
 ("main: health interval setting ignored", MN, "health_interval=_number(cfgd, \"health_interval_seconds\", Config.health_interval, HEALTH_INTERVAL_RANGE))", "health_interval=Config.health_interval)", UT),
 # ── updater.json writer
 ("installcfg: an existing updater.json is overwritten", IC, "    if path.exists():\n        return \"kept\", path", "    if False:\n        return \"kept\", path", UT),
 ("installcfg: empty thumbprint list accepted", IC, "    if not out:\n        raise ConfigError(\"at least one", "    if False:\n        raise ConfigError(\"at least one", UT),
 ("installcfg: malformed thumbprint accepted", IC, "        if not _THUMB.match(t):", "        if False:", UT),
 ("installcfg: plain http update address accepted", IC, "if u.scheme != \"https\" or", "if u.scheme not in (\"https\", \"http\") or", UT),
 ("installcfg: user name / password in the address accepted", IC, " or u.username or u.password", "", UT),
 ("installcfg: channel not validated", IC, "    if channel not in CHANNELS:\n        raise ConfigError(f\"channel must be", "    if False:\n        raise ConfigError(f\"channel must be", UT),
 ("installcfg: file never moved into place", IC, "    os.replace(tmp, path)", "    pass", UT),
 # ── available.json (updater side)
 ("flow: check does not write available.json", FL, "        if check_only and st == \"update_available\" and self.found:", "        if False:", UT),
 ("flow: up to date does not clear available.json", FL, "        elif st in (\"up_to_date\", \"success\"):", "        elif st in (\"success\",):", UT),
 ("flow: success does not clear available.json", FL, "        elif st in (\"up_to_date\", \"success\"):", "        elif st in (\"up_to_date\",):", UT),
 ("flow: a failed check clears available.json", FL, "        elif st in (\"up_to_date\", \"success\"):", "        elif st in (\"up_to_date\", \"success\", \"failed_no_change\"):", UT),
 ("flow: a roll back clears available.json", FL, "        elif st in (\"up_to_date\", \"success\"):", "        elif st in (\"up_to_date\", \"success\", \"rolled_back\"):", UT),
 ("flow: check overwrites the last RESULT (hides a failed update)", FL, "        if not check_only or res[\"state\"] not in (\"update_available\", \"up_to_date\"):", "        if True:", UT),
 ("state: release notes not cut", ST, "\"notes\": (notes or \"\")[:NOTES_LIMIT]", "\"notes\": (notes or \"\")", UT),
 ("state: available.json written in place instead of tmp + replace" + EQ % "atomicity is only visible with a crash between write and rename; no test can observe it without crash injection", ST, "    tmp = updates_dir / (AVAILABLE + \".tmp\")\n    with open(tmp", "    tmp = target\n    with open(tmp", UT),
 # ── available (backend side)
 ("gate: an update that is already running is still offered", GATE, "    if offered is None or (running is not None and offered <= running):", "    if offered is None:", GT),
 ("gate: the same version is offered", GATE, "offered <= running", "offered < running", GT),
 ("gate: release not newer than its own beta", GATE, "    rank = 2 if not m.group(2) else (1 if m.group(2).lower() == \"rc\" else 0)", "    rank = 1 if not m.group(2) else 0", GT),
 ("gate: every field of available.json returned", GATE, "    return {k: data.get(k) for k in AVAILABLE_FIELDS if k in data}", "    return data", GT),
 ("gate: a list in available.json crashes the endpoint", GATE, "    if not isinstance(data, dict):\n        return None\n    offered", "    offered", GT),
 ("gate: 'available' key always present (old answer shape changed)", GATE, "    if available:\n        out[\"available\"] = available", "    out[\"available\"] = available", GT),
 ("gate: a list in the result file crashes the endpoint", GATE, "if isinstance(data, dict) else {\"state\": \"none\"}", "if True else {\"state\": \"none\"}", GT),
 ("gate: last result open to every user", GATE, "def update_last_result(user=Depends(require_owner)):", "def update_last_result():", GT),
 # ── build tooling
 ("stage: updater not copied", STG, "        shutil.copytree(usrc, out_dir / M.UPDATER_PACKAGE, ignore=ignore)", "        pass", BT),
 ("stage: --require-updater ignored", STG, "    elif require_updater:", "    elif False:", BT),
 ("stage: relative backend folder breaks the updater lookup (the bug found while building S6c)", STG, "backend_dir.resolve().parent", "backend_dir.parent", BT),
 ("release check: backend / signing text in the updater folder not looked for", RCK, "        if role == \"updater\":\n            try:", "        if False:\n            try:", BT),
 ("release check: another program's folder inside the updater folder allowed", RCK, "        if role == \"updater\":\n            foreign", "        if False:\n            foreign", BT),
 ("release check: staged updater source not checked", RCK, "    out.extend(check_stage_updater(stage_dir))\n", "", BT),
 ("release check: secrets in the staged updater not looked for", RCK, "            if rx.search(data):\n                out.append(Finding(FAIL, \"S6\"", "            if False:\n                out.append(Finding(FAIL, \"S6\"", BT),
 ("manifest: sqlalchemy not forbidden in the updater", MAN, "    \"sqlalchemy\", \"psycopg2\", \"alembic\", \"fastapi\", \"uvicorn\", \"app.routers\"", "    \"psycopg2\", \"alembic\", \"fastapi\", \"uvicorn\", \"app.routers\"", BT),
 ("manifest: updater target is a windowed program", MAN, "\"entry\": \"entry_updater.py\", \"exe\": \"medverse_updater\", \"console\": \"force\"", "\"entry\": \"entry_updater.py\", \"exe\": \"medverse_updater\", \"console\": \"disable\"", BT),
 ("manifest: updater target may follow the backend", MAN, "\"nofollow\": [\"app\", \"sqlalchemy\"", "\"nofollow\": [\"sqlalchemy\"", BT),
 # ── installer text
 ("iss: empty TrustedThumbprints compiles", ISS, "#if TrustedThumbprints == \"\"", "#if False", IT),
 ("iss: the daily task runs apply", ISS, ".exe\\\"\" check\"\"\"", ".exe\\\"\" apply --yes\"\"\"", IT),
 ("iss: the daily task is ticked by default", ISS, "; Flags: unchecked; Check: HasBackend", "; Check: HasBackend", IT),
 ("iss: the shortcut installs silently", ISS, "'update','--pause'", "'apply','--yes'", IT),
 ("iss: Pascal writes updater.json itself (could overwrite)", ISS, "  // 1b) S6c:", "  SaveStringToFile(DataRoot + '\\config\\updater.json', '{}', False);\n  // 1b) S6c:", IT),
 ("iss: upgrade kills every medverse_updater.exe (also the copy running the upgrade)", ISS, "    RunHidden('taskkill.exe', '/IM medverse_launcher.exe /F', Code);", "    RunHidden('taskkill.exe', '/IM medverse_launcher.exe /F', Code);\n    RunHidden('taskkill.exe', '/IM medverse_updater.exe /F', Code);", IT),
 ("iss: the tasks page is asked on an upgrade", ISS, " or (PageID = wpSelectTasks);", ";", IT),
 ("iss: uninstall leaves the scheduled task", ISS, "Parameters: \"/Delete /F /TN \"\"Medverse\\Check for updates\"\"\"; Flags: runhidden waituntilterminated; RunOnceId: \"RemoveUpdateCheck\"", "Parameters: \"/Query /TN \"\"Medverse\\Check for updates\"\"\"; Flags: runhidden waituntilterminated; RunOnceId: \"RemoveUpdateCheck\"", IT),
 ("iss: write-config also on a LAN client", ISS, "  if HasBackend then\n  begin\n    if (not Exec(Dir + '\\updater\\medverse_updater.exe'", "  if True then\n  begin\n    if (not Exec(Dir + '\\updater\\medverse_updater.exe'", IT),
 ("build_installer: empty thumbprint list accepted", BLD, "if ($thumbs.Count -eq 0) {", "if ($false) {", IT),
 ("build_installer: thumbprints optional", BLD, "[Parameter(Mandatory = $true)][string[]]$TrustedThumbprints", "[string[]]$TrustedThumbprints", IT),
 ("build_installer: updater folder not release-checked", BLD, "check $UpdaterDist --role updater", "check $UpdaterDist --role launcher", IT),
 ("build_installer: http update address accepted", BLD, "^https://[^/@\\s?#]+", "^https?://[^/@\\s?#]+", IT),
 # ── release pipeline
 ("release: manifest never says the updater is included", RMAN, "if updater_version else {\"included\": False}", "if False else {\"included\": False}", RT),
 ("release: build does not pass the updater version", RBLD, "report=report, updater_version=version)", "report=report)", RT),
 ("release: Windows build does not need update address / thumbprints", RBLD, "for need in (\"pg_dist\", \"winsw\", \"update_base_url\", \"trusted_thumbprints\"):", "for need in (\"pg_dist\", \"winsw\"):", RT),
 ("release: updater Nuitka target not built", RBLD, "for target in (\"service\", \"launcher\", \"updater\"):", "for target in (\"service\", \"launcher\"):", RT),
 ("release: thumbprints not passed to the installer build", RBLD, "\"-TrustedThumbprints\", w[\"trusted_thumbprints\"],", "", RT),
]
RES = R.parent / "s6c_breakage_results.json"
INFLIGHT = R.parent / "s6c_inflight.json"
if INFLIGHT.exists():   # the sandbox may be restarted in the middle of a mutation: put the original text back FIRST
    f = json.load(open(INFLIGHT)); open(f["path"], "w", encoding="utf-8", newline="").write(f["src"]); INFLIGHT.unlink(); print("restored an interrupted mutation of", f["path"])
if not CHECK:   # the copy must be green before anything is broken, otherwise "CAUGHT" would mean nothing
    for cwd, tests in {(str(c), tuple(t)) for *_, (c, t) in M}:
        r = subprocess.run([PY, "-m", "pytest", *tests, "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-W", "ignore"], cwd=cwd, capture_output=True, text=True, timeout=280)
        if r.returncode != 0:
            sys.exit("BASELINE NOT GREEN in %s %s:\n%s" % (cwd, tests, r.stdout[-1500:]))
    print("baseline green for every test set", flush=True)
results = [tuple(x) for x in json.load(open(RES))] if (RES.exists() and not CHECK) else []
done = {n for n, r in results if not r.startswith("MUTATION NOT")}
for name, path, old, new, (cwd, tests) in M:
    if name in done:
        continue
    src = open(path, encoding="utf-8", newline="").read()
    o, n_ = (old.replace("\n", "\r\n"), new.replace("\n", "\r\n")) if "\r\n" in src else (old, new)
    n = src.count(o)
    if n != 1:
        results.append((name, "MUTATION NOT APPLICABLE (%d matches)" % n)); print(results[-1], flush=True); continue
    if CHECK:
        results.append((name, "applies once")); print(results[-1], flush=True); continue
    json.dump({"path": str(path), "src": src}, open(INFLIGHT, "w"))
    open(path, "w", encoding="utf-8", newline="").write(src.replace(o, n_))
    try:
        r = subprocess.run([PY, "-m", "pytest", *tests, "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-W", "ignore", "-x"], cwd=cwd, capture_output=True, text=True, timeout=250)
        results.append((name, "CAUGHT" if r.returncode != 0 else "NOT CAUGHT (tests still pass)"))
    except subprocess.TimeoutExpired:
        results.append((name, "TIMEOUT (check by hand)"))
    finally:
        open(path, "w", encoding="utf-8", newline="").write(src)
        INFLIGHT.unlink(missing_ok=True)
    print(results[-1], flush=True)
    json.dump(results, open(RES, "w"), indent=1)
if not CHECK:
    json.dump(results, open(RES, "w"), indent=1)
    print("CAUGHT %d / %d; not caught: %s" % (sum(1 for _, r in results if r == "CAUGHT"), len(results), [n for n, r in results if r != "CAUGHT"]))
