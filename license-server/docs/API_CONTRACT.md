# Licence server API contract (v1, step S3a)

Base path of the desktop-facing API: `/v1`. Admin API: `/admin/v1`. All bodies are JSON (UTF-8). All times are UTC, format `YYYY-MM-DDTHH:MM:SSZ`.
The desktop app (S3b) uses only the three `POST` endpoints below and `GET /v1/keys`. HTTPS is mandatory in production (terminated at the load balancer).

## 1. Errors

Every non-2xx answer has this shape. Branch on `code`, never on `message` (the message is English text for logs and support).

```json
{"error": {"code": "device_limit_reached", "message": "The device limit of this licence is reached.", "details": {"device_limit": 2}}}
```

| code | HTTP | when | what the desktop shows / does |
|---|---|---|---|
| `licence_unknown` | 404 | key not found or not a well-formed key | "Licence key not recognised" |
| `licence_expired` | 403 | `now >= expires_at` (details: `expires_at`) | read-only mode, offer renewal |
| `licence_not_started` | 403 | `now < starts_at` (details: `starts_at`) | "Licence starts on ..." |
| `licence_revoked` | 403 | revoked by the vendor | read-only mode at once, contact support |
| `device_limit_reached` | 409 | all slots used (details: `device_limit`) | "Deactivate another computer first, or contact support" |
| `wrong_tenant` | 403 | `tenant_id` sent does not match the licence's store | refuse: this licence belongs to another shop (ADR D8) |
| `device_unknown` | 404 | device id not registered | re-activate with the licence key |
| `device_auth_failed` | 401 | wrong device secret (e.g. an old copy of the install; the secret changes on every re-activation) | re-activate |
| `device_deactivated` | 403 | device was deactivated (by the user or by the vendor) | read-only, re-activate if a slot is free |
| `fingerprint_mismatch` | 403 | refresh came from a computer whose fingerprint differs from the activated one (copied install, or hardware change) | re-activate (S3b decides the wording) |
| `nonce_replayed` | 409 | this request nonce was already used | generate a new nonce, retry |
| `rate_limited` | 429 | too many requests (header `Retry-After`) | wait, retry |
| `invalid_request` | 422 | body does not match the schema (`details.fields`; the input values are NOT echoed) | bug in the client |
| `internal_error` | 500 | server fault, no detail | retry later; offline grace keeps billing running |

Admin API adds `auth_required` 401, `login_failed` 401, `account_locked` 423, `forbidden` 403, `not_found` 404, `conflict` 409.
Network failures and 5xx are NOT licence verdicts: the desktop keeps the last good token and its offline grace running.

## 2. Signed token (what every successful licence answer carries)

`token = base64url(header) "." base64url(payload) "." base64url(signature)` (JWS-like, written by hand, no JWT library needed).

* header: `{"alg":"EdDSA","kid":"<key id>","typ":"medverse-licence/1"}`. The verifier PINS `alg` and `typ`; anything else is refused.
* signature: Ed25519 over the bytes `b"medverse-licence-v1\x00" + header_b64 + "." + payload_b64` (ASCII). The prefix is the domain separation: the update-manifest key (S6a) and the key-set statement use other prefixes, so a signature made for one purpose is worthless for another.
* payload (all fields signed):

| field | example | meaning |
|---|---|---|
| `schema` | `1` | payload version |
| `licence_id` | uuid | licence |
| `tenant_id` | `CL-1E9A7F7E` | store id = the local `clients.client_code` (max 20 chars) |
| `device_id` | uuid | this installation's id on the server |
| `plan` | `standard` | plan name |
| `term` | `annual` | `monthly` or `annual` |
| `limits` | `{"device_limit":2,"max_users":10,"max_branches":2}` | limits the desktop applies (S3b) |
| `starts_at`, `expires_at` | ISO | validity window |
| `issued_at` | ISO | server time of this answer (the desktop stores it as "last trusted time", S3b clock-rollback rule) |
| `offline_grace_days` | `10` | 7 to 15 |
| `nonce` | echo of YOUR request nonce | binds the answer to one request: see replay protection |
| `response_id` | uuid | unique per answer (logging) |

Reference verifier: `license_server/verify.py` (standard library + `cryptography` only). COPY IT into the desktop app. `verify_licence_token(token, keys, expected_nonce=..., expected_tenant=..., expected_device=...)`; `licence_state(payload, now)` implements the proposed grace rule.

### Replay protection (two layers)
1. Client: choose a fresh random `nonce` (16 to 128 chars of `A-Za-z0-9_-+/=.`, 128 random bits recommended) for every activate / refresh request and pass `expected_nonce` when verifying. A captured old answer carries the old nonce and is refused (`nonce_mismatch`).
2. Server: every nonce is accepted once (any endpoint). A re-sent request gets `nonce_replayed`; a request that failed (for example `licence_unknown`) does not use up its nonce.

### Proposed offline rule for S3b (to be confirmed there)
Licensed while `starts_at <= now < expires_at` AND `now <= issued_at(last successful answer) + offline_grace_days`. After either limit: read-only mode (existing behaviour of `core/deps.py`). The desktop should try a refresh daily; a failed refresh because of network is not a verdict.

## 3. Desktop endpoints

### POST /v1/licences/activate
Request: `{"license_key": "MVLK-XXXXX-XXXXX-XXXXX-XXXXX", "tenant_id": "CL-...", "fingerprint_hash": "<64 hex>", "device_name": "FRONT-DESK-PC", "app_version": "1.0.3", "nonce": "..."}`
* `tenant_id` is OPTIONAL: leave it out on the very first activation (no local shop exists yet; the answer tells the installer which `client_code` to create), send the local `clients.client_code` on every later activation.
* `fingerprint_hash`: lower-case hex SHA-256 computed by the desktop (S3b). No raw hardware id is ever sent.
* Key typing is forgiving (case, spaces, dashes, O/0, I/L/1).

Answer 200: `{"token": "...", "kid": "lic-2026-1", "device_id": "<uuid>", "device_secret": "<43 chars>", "status": "activate" | "reactivate"}`
* `device_secret` is shown ONCE. Store it in `ProgramData\Medverse\license` (ACL protected). The server keeps only its hash.
* `reactivate` = this fingerprint was already registered on the licence (reinstall, or came back after deactivation). A reactivation of an already active device does not use another slot but issues a NEW secret (an old copy of the install stops working).
* Check order: unknown, revoked, wrong tenant, not started, expired, device limit.

### POST /v1/licences/refresh   (this is "verify / refresh")
Request: `{"device_id": "<uuid>", "device_secret": "...", "fingerprint_hash": "<64 hex>", "tenant_id": "CL-..." (optional), "app_version": "...", "nonce": "..."}`
Answer 200: `{"token": "...", "kid": "..."}` (a new token with a new `issued_at` and the CURRENT expiry, limits and plan: a renewal by the vendor arrives through this call).
Check order: device unknown, secret wrong, device deactivated, revoked, wrong tenant, not started, expired, fingerprint mismatch.

### POST /v1/devices/deactivate
Request: `{"device_id": "<uuid>", "device_secret": "..."}`. Answer 200: `{"status": "deactivated", "device_id": "..."}`. Idempotent (a retry after a lost answer also gives 200). The slot is free immediately.
A user whose old computer is dead cannot deactivate it themselves (the secret is gone): the vendor does it in the admin API (open question H5).

### GET /v1/keys
Public keys: `{"schema":1,"purpose":"licence","environment":"prod","token_alg":"EdDSA","token_typ":"medverse-licence/1","keys":[{"kid","alg":"Ed25519","public_key_b64","status":"active|next|retiring"}],"statement":"<token>"}`.
`statement` is the same list signed by the active key (`typ` `medverse-keyset/1`, domain `medverse-keyset-v1\0`). It lets an install that trusts the old key learn the new key (see KEYS_AND_ROTATION.md). The desktop MAY ignore this endpoint; the embedded file is the root of trust.

`GET /healthz` -> `{"status":"ok","version":"0.1.0"}` (503 `{"status":"error"}` when the database does not answer). No secrets, no key ids.

## 4. Admin API (for the S7 dashboard)

Auth: `POST /admin/v1/auth/login {"username","password"}` -> `{"token","expires_at","role","username"}`; send `Authorization: Bearer <token>`. Session 8 h (configurable), stored server-side as a hash, revocable (`/auth/logout`). 5 failed logins lock the account for 15 min. Password: at least 12 characters, Argon2id. MFA is NOT built (S7 item "if feasible").
Roles: `owner` (everything), `support` (customers, tenants, device deactivation, audit log, refused-request list, all reads), `viewer` (reads, no audit log, no refused-request list). With `LICENSE_ADMIN_REQUIRE_MFA=1` an account without two-step sign-in gets 403 `mfa_setup_required` everywhere except `/auth/*`.

| method + path | role | purpose |
|---|---|---|
| POST `/auth/login` `{username, password, otp?}`, `/auth/logout`, `/auth/change-password`; GET `/auth/me` | any | session. With two-step sign-in on, a login without `otp` answers 401 `mfa_required`; a wrong code answers `login_failed` and counts towards the lock-out; a code works once |
| POST `/auth/mfa/setup`, `/auth/mfa/enable {code}`, `/auth/mfa/disable {password, code}` | any (own account) | two-step sign-in (TOTP, 6 digits, 30 s). `setup` shows the secret once (503 `mfa_not_configured` without `LICENSE_MFA_KEY`); `enable` ends the account's other sessions; `disable` is refused (403) when the server requires it |
| POST `/admin-users/{id}/reset-mfa` | owner | lost phone: removes the second factor and ends that user's sessions |
| GET `/fleet/overview` | any | stale computers (14+ days), licences ending in 30 days, refused requests (24 h), sync pushes waiting / failing |
| GET `/fleet/devices?status=&version=&stale_days=&store_id=&q=&limit=&offset=` | any | every computer with shop, customer, reported version, `standing` (current / behind / unsupported / unknown, against the newest registered stable release), last seen. No fingerprint, no secret |
| GET `/fleet/versions` | any | count of active computers per reported version |
| GET `/fleet/denied?hours=&limit=` | support | recent refused activations / refreshes |
| GET `/fleet/sync/{store_id}` | owner | live sync health of one shop from the sync server (read-only; a 60 s owner ops token is minted per request). 502 `sync_unreachable`, 503 `sync_not_configured`, 404 when the sync server knows no such shop |
| GET `/releases`, GET `/releases/{id}` | any | the release register (detail includes the signed manifest as uploaded) |
| POST `/releases` `{manifest}` | owner | register a release: the manifest must verify against the PUBLIC update keys; FAKE, unsigned, wrong-key, licence-signed or malformed manifests are refused (422); same version + channel twice is 409. Records only: nothing is signed, uploaded or promoted |
| GET/POST `/admin-users`, PATCH `/admin-users/{id}` | owner | users (last active owner cannot be removed) |
| GET/POST `/customers`, GET/PATCH `/customers/{id}` | read any / write support | customers |
| GET/POST `/tenants` | read any / write support | stores; `store_id` generated as `CL-XXXXXXXX` unless given |
| POST `/licences` | owner | create; answer contains `license_key` ONCE (not stored) |
| GET `/licences?state=active|expired|revoked|not_started&tenant_id=&store_id=&limit=&offset=` | any | list |
| GET `/licences/{id}` | any | licence + tenant + devices + last 50 history rows |
| PATCH `/licences/{id}` | owner | plan, device_limit (not below active devices), grace days, max_users, max_branches |
| POST `/licences/{id}/renew` `{term?, expires_at?}` | owner | +1 month / +1 year counted from the later of old expiry and now; or explicit date |
| POST `/licences/{id}/revoke` `{reason}`, `/reinstate` | owner | revoke / undo |
| POST `/devices/{id}/deactivate` | support | free a slot |
| GET `/audit-log?entity_type=&entity_id=&action=&before_id=&limit=` | support | append-only history |
| GET `/summary` | any | counts for the dashboard header |
| GET `/keys` | any | public keys + signing kid |

Rate limits (fixed windows kept in the database, so all instances share them; configurable by environment variables):
activate 20/min per IP and 10 per 10 min per licence key; refresh 120/min per IP and 30/min per device; deactivate 20/min per IP; admin login 20/min per IP; admin API 120/min per session. Behind the AWS load balancer set `LICENSE_TRUST_PROXY_HOPS=1`, otherwise every client looks like the load balancer.
