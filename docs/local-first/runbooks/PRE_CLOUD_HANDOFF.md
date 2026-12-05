# Medverse local release and GitHub handoff

Paste the following into Codex before starting the cloud deployment.

```text
Work in C:\Billing Software Mediverese\Medical_billing_migration. Prepare the
current source for GitHub and produce a reproducible fresh Windows pilot before
starting the separate cloud licensing deployment.

1. Inspect Git status, the full diff, untracked source and the configured remote.
   Preserve existing work. Review installer, desktop app, updater, licence API,
   admin dashboard, migrations, website and changes to sync/gateway. Resolve
   unintended edits and verify the tracked file list includes the new source,
   tests, dependency manifests and migrations. Exclude generated artifacts,
   diagnostic logs, local data, keys and credentials. Scan the staged changes
   for secrets without echoing their values. Verify ignore rules and confirm no
   cloud release download is configured to point at a local pilot.

2. Read WINDOWS_PILOT.md and RELEASE_HOWTO.md in this directory. Verify that
   the build can run from a clean source checkout. If any necessary build logic
   lives only in backend/build/package-local-pilot.ps1 or another generated
   helper, move the reproducible logic into source or document the equivalent
   commands, with inputs supplied outside Git. Record prerequisites, dependency
   versions, PostgreSQL runtime provenance/checksum, build commands, output
   path, licence endpoint and signing steps. Prove the steps with a new build
   into an empty output directory and verify the EXE signature and SHA-256.

3. Test Single PC install on a clean Windows VM or isolated test machine.
   For a local pilot using the loopback URL, run the test licence service in
   that same environment. Confirm the desktop shortcut opens first-run setup,
   accepts a newly issued test key, and lets the shop owner choose credentials.
   Verify billing, revoke/reinstate, offline allowance, upgrade preserving data
   and uninstall. Run relevant licence server, dashboard, installer, updater,
   release and desktop test suites. Report any unavailable check separately.
   Ask before any new deletion of installed databases, backups, or credentials.

4. Review the final staged diff and git diff --check. Commit source and runbooks
   in coherent groups. Use a review branch unless the user explicitly requests
   a direct push to main. Push normally to the verified GitHub remote and report
   branch, commit hashes, test results and the local EXE path. Keep the pilot EXE
   out of GitHub and the public marketing download. Cloud deployment and the
   production-signed customer build follow after this checkpoint.
```
