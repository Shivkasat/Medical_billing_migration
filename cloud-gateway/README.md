# cloud-gateway (Medverse Local-First, step S3d)

The only place that holds the Gemini, Resend and WhatsApp credentials. The desktop product calls it with its signed licence token
(see docs/API_CONTRACT.md). Separate project: own package `cloud_gateway`, own tests, no import from `backend/` or `license-server/`
(`cloud_gateway/verify.py` is a byte copy of `license-server/license_server/verify.py`; a test checks that).

Run the tests (from this folder, no network, no real provider):
    pip install -r requirements-dev.txt
    python -m pytest

Run locally against SQLite (dev key file only!):
    GATEWAY_ENV=dev GATEWAY_DATABASE_URL=sqlite:///gateway.db GATEWAY_PUBLIC_KEYS_FILE=<dev key file> python -m cloud_gateway serve
Production: `python -m cloud_gateway migrate` first (Alembic 0001), then `serve` behind HTTPS (ALB / reverse proxy; set GATEWAY_TRUST_PROXY_HOPS).
`python -m cloud_gateway check` validates the configuration and the key file without starting anything.
NOT deployed anywhere; hosting (H1/H2) is open.
