#!/usr/bin/env python3
"""S6a deliberate breakages: each edit breaks one rule of the release pipeline (signature, downgrade, hash, fake marks, upload allowlist,
key custody ...) on a COPY of the repo; the release tests must fail.
Usage (from the repo root): python scripts/s6a_breakages.py <COPY of the repo, never the real one> [--check]
--check only verifies that every edit applies exactly once (no tests are run). Edits the copy it is given and restores each file.
Resumable: results go to <copy>/../s6a_breakage_results.json; finished mutations are skipped on a re-run."""
import json, subprocess, sys
from pathlib import Path
R = Path(sys.argv[1]); CHECK = "--check" in sys.argv; PY = sys.executable
REL = R / "release"; P = REL / "medverse_release"
V, G, PUB, BLD, SIG, MAN, MAIN = P / "update_verify.py", P / "guard.py", P / "publish.py", P / "build.py", P / "signing.py", P / "manifest.py", P / "__main__.py"
EQ = " [EQUIVALENT MUTANT: %s]"
M = [  # (name, file, old, new)
 ("verify: signature never checked", V, 'Ed25519PublicKey.from_public_bytes(pub).verify(signature, signing_input(doc["payload"]))', "pass"),
 ("verify: domain prefix dropped from the signed bytes", V, "return DOMAIN_UPDATE + canonical_bytes(payload)", "return canonical_bytes(payload)"),
 ("verify: algorithm not pinned", V, 'if sig.get("alg") != "Ed25519":', "if False:"),
 ("verify: unknown key id not refused", V, "    if pub is None:\n        raise UpdateError(\"unknown_kid\")", "    if False:\n        raise UpdateError(\"unknown_kid\")"),
 ("verify: fake manifests accepted", V, 'if payload["fake"] is not False and not allow_fake:', "if False:"),
 ("verify: channel not compared", V, 'if expected_channel is not None and payload["channel"] != expected_channel:', "if False:"),
 ("verify: downgrade allowed", V, "    if new < cur:", "    if False:"),
 ("verify: min supported version ignored", V, 'if cur < parse_version(payload["min_supported_version"]):', "if False:"),
 ("verify: installer hash not compared", V, 'if h.hexdigest() != inst["sha256"]:', "if False:"),
 ("verify: installer size not compared", V, 'if size != inst["size"]:', "if False:"),
 ("verify: key registry of another purpose accepted", V, 'registry.get("purpose") != "update"', 'registry.get("purpose") is None'),
 ("verify: min_supported newer than version accepted", V, 'if parse_version(payload["min_supported_version"]) > parse_version(payload["version"]):', "if False:"),
 ("verify: prerelease sorts after the release", V, '{None: 2, "rc": 1, "beta": 0}', '{None: 0, "rc": 1, "beta": 2}'),
 ("guard: FAKE marker file ignored", G, 'if (root / "FAKE_DO_NOT_UPLOAD.txt").exists():', "if False:"),
 ("guard: FAKE bytes in the installer ignored", G, "if FAKE_MARKER in head:", "if False:"),
 ("guard: fake=true in the signed manifest ignored", G, 'if payload["fake"] is not False:', "if False:"),
 ("guard: Authenticode not required at all", G, 'if payload["authenticode"] != "signed" or not has_pe_certificate_table(exe):', "if False:"),
 ("guard: only the manifest field is trusted, the PE is not looked at", G, 'if payload["authenticode"] != "signed" or not has_pe_certificate_table(exe):', 'if payload["authenticode"] != "signed":'),
 ("guard: a .env.* name inside the folder is not refused" + EQ % "the 'unexpected file' rule still refuses .env.production", G, 'or any(part.startswith(".env") for part in rel.parts)', ""),
 ("guard: exact '.env' removed from the forbidden set" + EQ % "the startswith rule beside it still refuses '.env'", G, 'FORBIDDEN_NAMES = {".env", ', "FORBIDDEN_NAMES = {"),
 ("guard: unexpected files tolerated", G, "if p.is_file() and not (p.name in LOCAL_ONLY or is_allowed_key(rel.as_posix())):", "if False:"),
 ("guard: forbidden suffix list not applied" + EQ % "the 'unexpected file' rule and the 'private' name rule refuse the same files", G, "if p.is_file() and (p.name.lower().endswith(FORBIDDEN_SUFFIXES) or", "if p.is_file() and (False or"),
 ("guard: raw (empty) Nuitka *.dist folder tolerated", G, 'if p.is_dir() and p.name.endswith((".dist", ".build")):', "if False:"),
 ("guard: key allowlist accepts any channel name", G, "channels/(latest-stable|beta)", "channels/([a-z-]+)"),
 ("guard: exactly-one-manifest rule dropped", G, "if len(manifests) != 1:", "if len(manifests) < 1:"),
 ("publish: keys not re-checked right before sending", PUB, 'if op.kind in ("put", "copy") and not guard.is_allowed_key(op.key):', "if False:"),
 ("publish: a released version can be overwritten", PUB, "if not op.overwrite and _exists(s3, bucket, op.key):", "if False:"),
 ("publish: channel file not compared with the release", PUB, "        _check_channel_file(root / chan, keys, payload)", "        pass"),
 ("publish: promote allows a downgrade", PUB, 'if V.parse_version(payload["version"]) < V.parse_version(cur["version"]):', "if False:"),
 ("publish: beta promote also copies to download/", PUB, 'if to_channel == "stable":', "if True:"),
 ("build: Windows steps run on a machine that has no Windows", BLD, '        raise RuntimeError("The Windows steps (Nuitka, Inno Setup, signtool) cannot run on this machine. For a dry run use --fake-windows.")', "        fake_windows = True; installer = Path(out) / 'x'; fake = True"),
 ("build: fake dry run reports the Windows steps as RAN", BLD, 'report.add(n, "windows-only", "NOT RUN", "needs Windows")', 'report.add(n, "windows-only", "RAN", "needs Windows")'),
 ("build: fake build claims Authenticode signed", BLD, 'authenticode = "not_run" if fake else', 'authenticode = "signed" if fake else'),
 ("build: no FAKE marker file", BLD, "    if fake:\n        (out / \"FAKE_DO_NOT_UPLOAD.txt\")", "    if False:\n        (out / \"FAKE_DO_NOT_UPLOAD.txt\")"),
 ("build: a released folder is rebuilt in place" + EQ % "mkdir(parents=True) without exist_ok raises FileExistsError anyway", BLD, "    if rel.exists():", "    if False:"),
 ("signing: key file inside the repo accepted", SIG, "if _inside(p, repo_root):", "if False:"),
 ("manifest: min_supported newer than version accepted", MAN, "    if V.parse_version(min_supported_version) > V.parse_version(version):", "    if False:"),
 ("manifest: two Alembic heads accepted", MAN, "    if len(heads) != 1:", "    if False:"),
 ("cli: private key may be written inside the repo", MAIN, "if signing._inside(out, signing.REPO_ROOT):", "if False:"),
 ("cli: upload is a real run without --execute", MAIN, "        if a.execute:\n            if not a.bucket:", "        if True:\n            if not a.bucket:"),
]
RES = R.parent / "s6a_breakage_results.json"
results = [tuple(x) for x in json.load(open(RES))] if (RES.exists() and not CHECK) else []
done = {n for n, r in results if not r.startswith("MUTATION NOT")}
for name, path, old, new in M:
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
        r = subprocess.run([PY, "-m", "pytest", "tests", "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-W", "ignore", "-x"], cwd=REL, capture_output=True, text=True, timeout=250)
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
