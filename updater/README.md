# updater/ - Medverse updater (local-first step S6b)

A SEPARATE program (not inside the service or the launcher): it downloads the signed installer, checks it, asks the running Medverse "is it safe now?", takes a safety backup, keeps the old program folder, runs the silent upgrade, checks that the new version is healthy and migrated, and **rolls back on any failure**. Standard library + `cryptography`. Decision record: D20 (proposed) in [DECISIONS.md](../docs/local-first/decisions/DECISIONS.md); how to run it: [RELEASE_HOWTO.md](../docs/local-first/runbooks/RELEASE_HOWTO.md).

    cd updater
    python -m pip install -r requirements.txt pytest
    python -m pytest -q                                    # the tests (a real local HTTP server plays the release server; no AWS, no Windows needed)
    python -m medverse_updater check  [--home <ProgramData\Medverse>]      # changes nothing
    python -m medverse_updater apply  [--yes] [--wait-seconds 300]
    python -m medverse_updater status

| File | What |
|---|---|
| `medverse_updater/verify.py` | byte-identical copy of `release/medverse_release/update_verify.py` (a test enforces it) |
| `medverse_updater/net.py` | https-only download with progress, resume (Range) and a size limit |
| `medverse_updater/authenticode.py` | `Get-AuthenticodeSignature` check: status `Valid` AND signer thumbprint pinned |
| `medverse_updater/flow.py` | the flow and the roll back |
| `medverse_updater/ports.py` | `sc.exe`, `medverse_service.exe db ...`, the silent installer, loopback JSON (Windows implementations; fakes in tests) |
| `medverse_updater/state.py` | `updates\update.log`, `updates\last_update_result.json`, lock |
| `tests/` | scenarios: success, bad hash, bad signature, interrupted + resumed download, failed migration, installer failure, roll back, failed roll back, not safe, backup failure, disk full, downgrade, fake / wrong channel ... |

Backend side (same step): `GET /api/update/safe` (loopback only) and `GET /api/update/last-result` (owner) in `backend/app/desktop/update_gate.py`; `medverse_service.exe db ...` (the database CLI inside the compiled exe); the owner's **Updates** page in the frontend.

**Packaged (S6c, never run on Windows):** Nuitka target `updater` (`backend\scripts\build_desktop.ps1 -Target updater`, release check role `updater`), installed to `{app}\updater\` by `installer\medverse.iss`. New in S6c: `selfcopy.py` (apply runs from `<home>\updates\runner\`, D21 A), `installcfg.py` (`write-config`, used by the installer; never overwrites), `update` (the Start-menu command: check, notes, ask, apply), `updates\available.json` written by `check`, health settings in `updater.json`. `updater.included` is `true` in the release manifest. See RELEASE_HOWTO and Test 23.
