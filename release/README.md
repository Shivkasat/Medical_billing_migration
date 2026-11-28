# release/ - Medverse release pipeline (local-first step S6a)

Builds ONE release folder (signed installer + signed manifest + channel files) and uploads / promotes it. **Default is a dry run; nothing talks to AWS without `--execute`.** Full instructions: [docs/local-first/runbooks/RELEASE_HOWTO.md](../docs/local-first/runbooks/RELEASE_HOWTO.md). Decision record: D19 (proposed) in [DECISIONS.md](../docs/local-first/decisions/DECISIONS.md).

    cd release
    python -m pip install -r requirements.txt pytest
    python -m pytest -q                                            # the tests (Linux or Windows)
    python -m medverse_release gen-keypair --private-out <path outside the repo> --kid upd-1
    python -m medverse_release build --version 1.0 --channel beta --min-supported 1.0 --notes "..." --out <folder> [--fake-windows]
    python -m medverse_release verify <folder>
    python -m medverse_release upload <folder> [--execute --bucket B]
    python -m medverse_release promote <folder> --to stable [--execute --bucket B --distribution-id D]

| File | What |
|---|---|
| `medverse_release/update_verify.py` | stand-alone verifier of signed manifests (the S6b updater copies this one file) |
| `medverse_release/signing.py` | the update key (env / file outside the repo), `sign_payload` |
| `medverse_release/manifest.py` | release metadata, Alembic head, SHA-256 |
| `medverse_release/guard.py` | what may be uploaded; refuses FAKE, unsigned, tampered, raw Nuitka output, `.env`, keys ... |
| `medverse_release/publish.py` | upload / promote plans, executor (boto3 client injected; fakes in tests) |
| `medverse_release/build.py` | the orchestrator: Linux-real steps vs Windows-only steps, FAKE placeholder for dry runs |
| `keys/update_public_keys.json` | PUBLIC update keys (DEV key until you replace it) |
| `tests/` | `pytest` suite (no network, no AWS, no Windows needed) |
