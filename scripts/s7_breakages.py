#!/usr/bin/env python3
"""S7 deliberate breakages (admin dashboard: two-step sign-in, fleet views, release register, sync status proxy, static UI, dashboard source) on a COPY of the repo;
the tests that guard each rule must fail.
Usage: python scripts/s7_breakages.py <COPY of the repo, never the real one> [--check]
--check only verifies that every edit applies exactly once. Resumable; an interrupted mutation is restored first; the copy must be green before anything is broken.
Results: <copy>/../s7_breakage_results.json (copy it to docs/local-first/testing/evidence/). Line endings: the repository uses CRLF; edits are written with \\n and converted."""
import json, subprocess, sys
from pathlib import Path
R = Path(sys.argv[1]); CHECK = "--check" in sys.argv; PY = sys.executable
LS, AD = R / "license-server", R / "admin-dashboard"
L = LS / "license_server"
MFA, ADM, RTR, DEP, CFG, FLT, REL, SYN, MAIN = (L / "services" / "mfa.py", L / "services" / "admin.py", L / "routers" / "admin.py", L / "routers" / "deps.py", L / "config.py",
                                              L / "services" / "fleet.py", L / "services" / "releases.py", L / "services" / "sync_status.py", L / "main.py")
MIG = LS / "alembic" / "versions" / "0003_admin_mfa_and_releases.py"
FMT, API, RELP = AD / "src" / "lib" / "format.ts", AD / "src" / "lib" / "api.ts", AD / "src" / "pages" / "Releases.tsx"
EQ = " [EQUIVALENT MUTANT: %s]"
PYT = lambda *t: (LS, [PY, "-m", "pytest", *t, "-o", "addopts=", "-q", "-p", "no:cacheprovider", "-W", "ignore", "-x"])
DT, MT, GT = PYT("tests/test_s7_dashboard_api.py"), PYT("tests/test_s7_mfa.py"), PYT("tests/test_s7_migration_cli.py")
FE = (AD, ["node", "scripts/run_node_tests.mjs"])
M = [  # (name, file, old, new, (cwd, command))
 ("mfa: no clock drift allowed", MFA, "WINDOW = 1", "WINDOW = 0", MT),
 ("mfa: three steps of drift allowed", MFA, "WINDOW = 1", "WINDOW = 3", MT),
 ("mfa: a code can be used twice (no replay check)", MFA, "        if last_step is not None and step <= last_step:\n            continue\n", "", MT),
 ("mfa: 8 digits", MFA, "DIGITS = 6", "DIGITS = 8", MT),
 ("mfa: spaces in the code refused", MFA, "code = (code or \"\").strip().replace(\" \", \"\")", "code = (code or \"\").strip()", MT),
 ("mfa: code compared with == instead of compare_digest" + EQ % "timing only; not observable in a unit test", MFA, "hmac.compare_digest(code_at(secret_b32, step), code)", "code_at(secret_b32, step) == code", MT),
 ("admin: login does not ask for the code", ADM, "            if not otp:\n                raise E.MfaRequired()", "            if False:\n                raise E.MfaRequired()", MT),
 ("admin: a wrong code does not count towards the lock-out", ADM, "# a wrong code counts like a wrong password (lock-out), and looks the same\n                user.failed_logins += 1", "# x\n                user.failed_logins += 0", MT),
 ("admin: the accepted step is not remembered (replay)", ADM, "            user.mfa_last_step = step\n        user.failed_logins, user.locked_until, user.last_login_at = 0, None, now", "        user.failed_logins, user.locked_until, user.last_login_at = 0, None, now", MT),
 ("admin: the secret is stored in clear", ADM, "user.totp_secret_enc, user.mfa_last_step = mfa_svc.encrypt(ctx.settings.mfa_key, secret), None", "user.totp_secret_enc, user.mfa_last_step = secret, None", MT),
 ("admin: enabling does not end the other sessions", ADM, "        s.revoked_at = now                                      # other sessions were opened without the second factor", "        pass", MT),
 ("admin: turning off needs no password", ADM, "if not verify_password(user.password_hash, password) or secret is None or", "if secret is None or", MT),
 ("admin: reset leaves the user's sessions open", ADM, "        s.revoked_at = now\n    audit.write(db, now, actor_type=\"admin\", actor_id=actor.actor_id, action=\"admin.mfa_reset\"", "        pass\n    audit.write(db, now, actor_type=\"admin\", actor_id=actor.actor_id, action=\"admin.mfa_reset\"", MT),
 ("admin: a lost key lets the user in", ADM, "            if secret is None:\n                raise E.MfaNotConfigured()", "            if secret is None:\n                pass", MT),
 ("router: support may reset another user's two-step sign-in", RTR, "def reset_mfa(user_id: uuid.UUID, request: Request, p: svc.Principal = Depends(OWNER)):", "def reset_mfa(user_id: uuid.UUID, request: Request, p: svc.Principal = Depends(SUPPORT)):", MT),
 ("router: turning two-step off is allowed when the server requires it", RTR, "    if ctx.settings.admin_require_mfa:\n        raise E.Forbidden(\"This server requires", "    if False:\n        raise E.Forbidden(\"This server requires", MT),
 ("deps: required two-step sign-in is not enforced", DEP, "    if enforce_mfa and ctx.settings.admin_require_mfa and not p.mfa:", "    if False:", MT),
 ("deps: enforcement is off by default", DEP, "def principal_dep(request: Request, enforce_mfa: bool = True)", "def principal_dep(request: Request, enforce_mfa: bool = False)", MT),
 ("config: required two-step sign-in without a key accepted", CFG, "    if s.admin_require_mfa and not s.mfa_key:", "    if False:", MT),
 ("config: the MFA key shows in repr / logs", CFG, "mfa_key: str | None = field(default=None, repr=False)", "mfa_key: str | None = None", MT),
 ("fleet: stale list includes deactivated computers", FLT, "stmt = stmt.where(Device.status == \"active\", Device.last_seen_at < now - timedelta(days=stale_days))", "stmt = stmt.where(Device.last_seen_at < now - timedelta(days=stale_days))", DT),
 ("fleet: too old is shown as only behind", FLT, "        return \"unsupported\"", "        return \"behind\"", DT),
 ("fleet: unknown version is shown as current", FLT, "    if v is None:\n        return \"unknown\"", "    if v is None:\n        return \"current\"", DT),
 ("fleet: version table counts deactivated computers", FLT, ".where(Device.status == \"active\", Licence.status == \"active\", Licence.expires_at > now)", ".where(Licence.status == \"active\", Licence.expires_at > now)", DT),
 ("fleet: a beta release counts as the latest stable", FLT, "select(Release).where(Release.channel == \"stable\")", "select(Release)", DT),
 ("fleet: latest release chosen by text, not version number", FLT, "key=lambda r: _pv(r.version) or (0,)", "key=lambda r: r.version", DT),
 ("fleet: device list leaks the fingerprint", FLT, "\"customer_id\": str(c.id)} for d, l, t, c in rows]", "\"customer_id\": str(c.id), \"fingerprint\": d.fingerprint_hash} for d, l, t, c in rows]", DT),
 ("router: viewers may read refused requests", RTR, "limit_: int = Query(100, alias=\"limit\", ge=1, le=500), p: svc.Principal = Depends(SUPPORT)):", "limit_: int = Query(100, alias=\"limit\", ge=1, le=500), p: svc.Principal = Depends(ANY)):", DT),
 ("router: support may read the sync server", RTR, "def fleet_sync(store_id: str, request: Request, p: svc.Principal = Depends(OWNER)):", "def fleet_sync(store_id: str, request: Request, p: svc.Principal = Depends(ANY)):", DT),
 ("router: support may register a release", RTR, "def register_release(body: ReleaseRegister, request: Request, p: svc.Principal = Depends(OWNER)):", "def register_release(body: ReleaseRegister, request: Request, p: svc.Principal = Depends(SUPPORT)):", DT),
 ("sync: the ops token lives an hour", SYN, "issued_at=ctx.clock.now(), ttl_seconds=60)", "issued_at=ctx.clock.now(), ttl_seconds=3600)", DT),
 ("sync: unknown shop answered as a server failure", SYN, "    if code == 404:\n        raise E.NotFound(", "    if False:\n        raise E.NotFound(", DT),
 ("sync: the reader posts instead of reading", SYN, "method=\"GET\"", "method=\"POST\"", DT),
 ("releases: a FAKE manifest is accepted", REL, "verify_manifest_document(manifest_text, keys)", "verify_manifest_document(manifest_text, keys, allow_fake=True)", DT),
 ("releases: a duplicate is a validation error, not a conflict", REL, "raise E.Conflict(f\"Version", "raise E.InvalidRequest(f\"Version", DT),
 ("releases: registering is not audited", REL, "action=\"release.register\"", "action=\"release.reg\"", DT),
 ("main: files outside the dashboard folder are served", MAIN, "if path and target.is_file() and (root == target.parent or root in target.parents):", "if path and target.is_file():", DT),
 ("main: a missing asset is answered with the page", MAIN, "        if path and \".\" in path.rsplit(\"/\", 1)[-1]:\n            return Response(status_code=404)                 # a missing asset is a 404, not the page\n", "", DT),
 ("main: inline scripts allowed", MAIN, "script-src 'self';", "script-src 'self' 'unsafe-inline';", DT),
 ("main: the page may be framed", MAIN, "; frame-ancestors 'none'", "", DT),
 ("main: the page is cacheable" + EQ % "a global middleware in main.py already sets Cache-Control: no-store on every response", MAIN, "page = {**secure, \"Cache-Control\": \"no-store\"}", "page = {**secure}", DT),
 ("migration: wrong parent revision", MIG, "down_revision = '0002'", "down_revision = '0001'", GT),
 ("migration: new NOT NULL column without a default", MIG, "sa.Column('mfa_enabled', sa.Boolean(), nullable=False, server_default=sa.false())", "sa.Column('mfa_enabled', sa.Boolean(), nullable=False)", GT),
 ("dashboard: viewers see the admin users page", FMT, "PAGES.filter((p) => p !== \"users\" && p !== \"audit\")", "PAGES.filter((p) => p !== \"audit\")", FE),
 ("dashboard: support counts as owner for owner-only actions", FMT, "return what === \"support\" ? role === \"owner\" || role === \"support\" : role === \"owner\";", "return role === \"owner\" || role === \"support\";", FE),
 ("dashboard: any text is accepted as a page id", FMT, "/^[A-Za-z0-9_-]{1,64}$/", "/^.{1,64}$/", FE),
 ("dashboard: a manifest of any shape is accepted", FMT, "if (!d || typeof d !== \"object\" ||", "if (false &&", FE),
 ("dashboard: the code prompt text is gone", FMT, "  if (e?.code === \"mfa_required\") return \"Enter the 6-digit code from your authenticator app.\";\n", "", FE),
 ("dashboard: the session token goes to localStorage", API, "sessionStorage.setItem(KEY", "localStorage.setItem(KEY", FE),
 ("dashboard: requests may be cached", API, "method, cache: \"no-store\",", "method,", FE),
 ("dashboard: a promote request exists", RELP, "post<Rel>(\"/releases\"", "post<Rel>(\"/releases/promote\"", FE),
]
RES = R.parent / "s7_breakage_results.json"
INFLIGHT = R.parent / "s7_inflight.json"
if INFLIGHT.exists():   # the sandbox may be restarted in the middle of a mutation: put the original text back FIRST
    f = json.load(open(INFLIGHT)); open(f["path"], "w", encoding="utf-8", newline="").write(f["src"]); INFLIGHT.unlink(); print("restored an interrupted mutation of", f["path"])
if not CHECK:   # the copy must be green before anything is broken, otherwise "CAUGHT" would mean nothing
    for cwd, cmd in {(str(c), tuple(x for x in t if x != "-x")) for *_, (c, t) in M}:
        r = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, timeout=280)
        if r.returncode != 0:
            sys.exit("BASELINE NOT GREEN in %s %s:\n%s" % (cwd, cmd, r.stdout[-1500:]))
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
        r = subprocess.run(list(tests), cwd=cwd, capture_output=True, text=True, timeout=250)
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
