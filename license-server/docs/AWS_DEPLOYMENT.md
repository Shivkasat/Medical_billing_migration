# AWS deployment notes (proposal only: NOTHING was deployed, no AWS account was touched)

Status labels: **PROPOSAL** = my design choice, **VERIFIED (docs)** = checked in AWS documentation on 13 Nov 2026, **NOT VERIFIED** = needs checking before you rely on it.

## 1. Shape (PROPOSAL)
```
desktop apps --HTTPS--> Route 53 (licence.<your-domain>) --> ALB (ACM certificate, TLS 1.2+)
                                                              |
                                                   ECS Fargate service, 2 tasks (license-server container, uvicorn, port 8480)
                                                     |-- RDS PostgreSQL 16 (Multi-AZ, private subnets, encrypted, automated backups)
                                                     |-- KMS key ECC_NIST_EDWARDS25519 (kms:Sign, kms:GetPublicKey only)
                                                     |-- CloudWatch Logs
```
* One container image, command `python -m license_server` (it reads `LICENSE_HOST=0.0.0.0` and `LICENSE_PORT=8480`; uvicorn runs the app factory).
* Run `python -m license_server.cli migrate` as a one-off ECS task BEFORE a new version takes traffic (not at container start: two tasks would race). Alembic uses its own `alembic_version` table in the licence database.
* Tasks are stateless; the rate limiter and nonce store live in PostgreSQL, so 2 or more tasks behave as one.
* Set `LICENSE_TRUST_PROXY_HOPS=1` (one hop: the ALB) so rate limits see real client addresses. Without it every desktop app shares one limit bucket.
* The admin API is on the same service in S3a. PROPOSAL for S7: a second ALB listener rule (or a separate host name `admin.<domain>`) restricted by an AWS WAF IP allow-list or reachable only through a VPN, so the admin login is not on the public internet.
* Health check: `GET /healthz` (200 / 503). Do not point the check at `/v1/*`.

## 2. Environment of the container (all PROPOSAL; names are the real settings read by `config.py`)
| variable | value |
|---|---|
| `LICENSE_ENV` | `prod` (refuses a dev public-key file; docs/OpenAPI off) |
| `LICENSE_DATABASE_URL` | from Secrets Manager (ECS `secrets:`), `postgresql+psycopg2://license_app:...@<rds-endpoint>/license?sslmode=require` |
| `LICENSE_SIGNER` | `kms` |
| `LICENSE_KMS_KEY_ID` | alias or ARN of the Ed25519 KMS key |
| `LICENSE_KEY_ID` | `lic-2026-1` (the kid in `keys/license_public_keys.json`) |
| `AWS_REGION` | the region of the KMS key |
| `LICENSE_TRUST_PROXY_HOPS` | `1` |
| `LICENSE_PUBLIC_KEYS_FILE` | default (`keys/license_public_keys.json`, baked into the image; it is public data) |
No signing key variable exists for KMS: the task role signs through the KMS API. `LICENSE_SIGNING_KEY_B64` must NOT be set in production.

## 3. IAM and database
* Task role: `kms:Sign` and `kms:GetPublicKey` on the one key ARN. Nothing else on KMS. Secrets Manager `GetSecretValue` on the database secret only. (PROPOSAL)
* KMS key policy: administrators (create, describe, schedule deletion) are NOT the task role; deletion waiting period 30 days. (PROPOSAL)
* Two PostgreSQL roles: `license_owner` (runs migrations, owns the tables, can drop the audit trigger) and `license_app` (the service: `SELECT/INSERT/UPDATE/DELETE` on tables, no DDL). The audit trigger plus the app role not owning the table means a compromised app login cannot rewrite `audit_log`. (PROPOSAL; the trigger itself is VERIFIED by tests; the role split is NOT yet exercised: the tests run as a superuser)
* Security groups: ALB 443 from the internet; tasks accept 8480 only from the ALB; RDS accepts 5432 only from the tasks.

## 4. Operations (PROPOSAL)
* Alarms: 5xx rate, `healthz` failing, RDS CPU/storage, KMS `Sign` throttling (NOT VERIFIED: KMS request quota for asymmetric `Sign`; at one refresh per device per day it should not matter, but check).
* Logs contain no licence keys, device secrets, passwords, tokens or request bodies (tests assert this for the live paths); the ALB access log carries URL paths only. Keep it that way: never enable body logging on the ALB / WAF.
* Cron (EventBridge scheduled ECS task) daily: `python -m license_server.cli prune` (old nonces, rate-limit rows, expired admin sessions).
* Backups: RDS automated backups + a manual snapshot before every migration. Point-in-time restore of the licence database loses at most the minutes since the last backup; devices keep working on their last token (grace), which is the reason `offline_grace_days` is not shorter.
* Key rotation: docs/KEYS_AND_ROTATION.md. Asymmetric KMS keys are NOT rotated automatically (VERIFIED docs).
* A container image build file is NOT included (Docker is not available in the sandbox, so I would not be able to test it). Add `Dockerfile` when the hosting choice is made.

## 5. Open hosting questions (need your answers)
H1. **Region** (Q3): which AWS region? Check that `ECC_NIST_EDWARDS25519` is offered there (NOT VERIFIED for any region). If your customers are in India, ap-south-1 (Mumbai) is the natural pick, but I could not verify KMS Ed25519 availability there.
H2. **Domain**: do you own one? Proposed `licence.<domain>` for the API and `admin.<domain>` for the dashboard, `updates.<domain>`/`downloads.<domain>` later (S6a).
H3. **Compute**: ECS Fargate (proposed), App Runner, or one EC2/Lightsail box? A single small box is cheaper but a single point of failure for activations (the desktop keeps billing during the offline grace, so an outage of a few hours does no harm; the cost of being down is new activations and renewals).
H4. **Database**: RDS PostgreSQL Multi-AZ (proposed) or single-AZ to start? Backup retention in days?
H5. **Who can deactivate a dead PC?** Now only the vendor through the admin API (the device secret is lost with the PC). Do you want self-service with the licence key plus an e-mail OTP later?
H6. **Plans and limits**: the catalogue in `plans.py` (`starter` 1 device / 3 users / 1 branch, `standard` 2 / 10 / 2, `pro` 5 / 50 / 5) is a PLACEHOLDER. Real names, device limits, user and branch limits, price points?
H7. **Admin access**: VPN / IP allow-list for the admin host? MFA is not built (S7); is SMS/TOTP acceptable for the first release?
H8. **Admin accounts**: who gets owner, who gets support, who gets viewer? Is a second owner needed for recovery (the last owner cannot be disabled)?
H9. **Q6 (device counting)**: this server counts every activated device. The S1 default says LAN client PCs do not count and only server/standalone installs do. Nothing in S3a distinguishes them; S3b/S4 must not activate LAN clients, or a `role` field has to be added. Confirm.
H10. **Grace semantics**: is "billing may continue for `offline_grace_days` after the last successful refresh, never beyond `expires_at`" what you want, or should grace also extend past expiry (payment lateness)?
H11. **Monitoring/alerting** target: e-mail, WhatsApp, Slack? **Data location/retention**: how long are activation history and audit log kept (nothing is deleted today)?
H12. **Code signing / SmartScreen** (Q2) is unrelated to this server but gates S3c.
