# Cloud gateway API contract (S3d)

Base: `https://<gateway host>` (host not decided: H1/H2 open). Version prefix `/v1`. JSON in, JSON out, UTF-8. The only caller is the Medverse desktop
product. Nothing here is a public API.

## 1. Conventions
* Every answer carries `X-Request-Id` and `Cache-Control: no-store`.
* Success: `200 {"success": true, ...}`. Error: `{"error": {"code": "<code>", "message": "<text safe to show>", "details": {"retryable": true|false, ...}}}`.
* `details.retryable` tells the client whether trying again later can help. The provider's own error text is NEVER forwarded (it can name keys, accounts, domains).
* Request bodies must send `Content-Length` (chunked uploads are refused). Caps: bill-scan 12 MB, e-mail 16 MB, WhatsApp 32 KB.
* Fields not listed are refused (`invalid_request`, field names only, never values).
* Order of checks: failed-auth throttle, token, request shape, rate limit and quota (one transaction), provider call, refund on failure.

## 2. Authentication: the signed licence token
Headers on every `/v1/*` call:
```
Authorization: Bearer <licence token>        the token the licence server issued to this PC (S3a format, Ed25519, EdDSA)
X-Medverse-Tenant: <store id>                = tenant_id in the token = clients.client_code on the desktop
```
Checks, in this order (all against the gateway's own clock):
1. Token shape and signature: `kid` must be on the gateway's public key list (the same file format and the same kids as the desktop's list; every
   listed kid verifies: active, next, retiring), `alg` pinned to EdDSA, `typ` pinned, signature over a licence-specific domain prefix
   (a key-list signature is worthless here), token from the future (> 10 min) refused. Reasons: `token_invalid` + `details.reason`
   (`malformed`, `unsupported_alg`, `unsupported_typ`, `unknown_kid`, `bad_signature`, `issued_in_future`, `bad_payload`).
2. `X-Medverse-Tenant` present, well formed and equal to the token's tenant: else `invalid_request` / `wrong_tenant`.
3. Operator denylist (tenant, licence or device id): `licence_revoked`.
4. `starts_at <= now < expires_at`: else `licence_not_started` / `licence_expired`.
5. Token age: `now - issued_at <= min(GATEWAY_TOKEN_MAX_AGE_HOURS (default 72), offline_grace_days * 24)`: else `token_stale`.
   The desktop answers `token_stale` by refreshing its licence once and retrying once.

### 3. What a stateless gateway can NOT know, and how it stays safe
| Cannot know offline | Why | What keeps it safe |
|---|---|---|
| Revocation before the token ages out | no call to the licence server | (a) a revoked licence cannot get a new token (the licence server refuses `refresh`), so its last token dies at the age limit, default 72 h; (b) the operator denylist (JSON file, re-read when it changes) blocks at once; (c) quotas bound the cost in between |
| Device deactivated / licence moved to another PC | same | same as above |
| A copied token (it is a bearer credential; the gateway has no device secret) | the licence server stores only a hash of the device secret | token lifetime of 72 h, per-tenant rate limits and quotas, denylist; a stolen token is used only for the shop's own allowance. Future option (needs a licence-server change): put a gateway MAC key into the signed payload and have the desktop sign each request |
| Plan change or a shortened expiry | token content is frozen at issue time | age limit |
| A deleted tenant | no tenant table | age limit + denylist |
| Whether the desktop clock is right | | the gateway uses ITS OWN clock |
A licence server outage longer than the age limit pauses cloud services (not billing) until the next successful refresh. Raise the limit if that is too strict
(trade-off: a longer window for a revoked licence).

## 4. Endpoints
### POST /v1/bill-scan
```
{"image_base64": "<JPG|PNG|WEBP, <= 8 MB decoded>", "mime_type": "image/jpeg", "model": null, "thinking": null}
```
`model` / `thinking` are optional and must be on the gateway's allowed list (the desktop does not send them). The PROMPT and the response schema are the gateway's own.
`200`: `{"success": true, "raw": {<model JSON, to be cleaned by the desktop's normalize_scan>}, "model": "...", "thinking": "default", "fallback_used": false, "seconds": 7.4, "usage": {"in": 0, "out": 0, "thinking": 0, "total": 0}, "cost_usd": 0.0012}`
Gemini key travels in a header, never a URL. Retries 429/5xx twice with 2 s / 5 s; falls back to the next configured model only when no model was picked.

### POST /v1/email/send
```
{"to": "a@b.com", "subject": "...", "html": "...", "text": "...", "attachments": [{"filename": "INV-1.pdf", "content_base64": "..."}],
 "headers": {"List-Unsubscribe": "<https://...>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}, "idempotency_key": "inv:12:abc", "from_name": "Shop name", "reply_to": "shop@x.com"}
```
One recipient. The sender ADDRESS is the gateway's (a verified domain); the shop only chooses the display name and the reply-to. Only the two List-Unsubscribe headers are allowed. Max 5 attachments / 10 MB together.
`200 {"success": true, "status": "sent", "id": "<provider id>"}` (accepted, not delivered) or `{"status": "skipped", "reason": "email_off|dry_run|sandbox", "message": "..."}` (a skip is not an error and is not counted).

### POST /v1/whatsapp/send
```
{"to": "919876543210", "kind": "template", "template": "invoice", "params": ["Shop name", "INV-12", "Rs 540.00"]}
{"to": "919876543210", "kind": "text", "text": "..."}        # only inside a 24 h window the CUSTOMER opened; a desktop cannot know that, so it does not use it
```
Template keys are the gateway's (`invoice`, `reminder`, 3 parameters each; names/language configurable). Parameters are cleaned for Meta (no newlines/tabs). The sender number is the store's own number when the operator mapped one (`GATEWAY_WHATSAPP_SENDERS_JSON`), else the platform number; the Meta token never leaves the gateway.
`200 {"success": true, "status": "sent", "id": "wamid..."}` or `skipped` (dry run).

### GET /v1/usage
`200 {"success": true, "tenant_id": "...", "usage": {"bill_scan": {"day": {"used": 2, "limit": 30, "remaining": 28}, "month": {...}}, "email": {...}, "whatsapp": {...}}, "per_minute": {...}}`

### GET /healthz  (no auth)
`200 {"status": "ok", "version": "..."}` or `503 {"status": "error"}` (database down). No configuration, no key ids.

## 5. Errors
| code | HTTP | retryable | meaning |
|---|---|---|---|
| token_missing | 401 | no | no / malformed Authorization header |
| token_invalid | 401 | no | see reasons in section 2 |
| token_stale | 401 | yes (after a licence refresh) | token older than the age limit |
| licence_expired / licence_not_started | 403 | no | validity window |
| licence_revoked | 403 | no | denylist |
| wrong_tenant | 403 | no | header differs from the token |
| rate_limited | 429 | yes (`Retry-After`) | per-minute limit, or too many failed authentications from one address |
| quota_exceeded | 429 | no | `details`: `endpoint`, `period` (day/month), `limit`, `resets_at` |
| invalid_request | 422 | no | `details.fields` = field names |
| payload_too_large | 413 | no | |
| vendor_busy | 503 | yes | provider 429/5xx |
| vendor_unavailable | 503 | yes | provider unreachable / unexpected answer |
| vendor_not_configured | 503 | no | OUR key/sender missing or refused (details never name it) |
| vendor_rejected | 502 | no | provider refused this request (bad address, bad photo) |
| model_unavailable | 502 | no | model not available to our key |
| scan_truncated | 422 | no | bill too long for one answer (scan in two photos) |
| scan_empty | 502 | yes | nothing read |
| recipient_unreachable | 422 | no | WhatsApp: number cannot receive |
| whatsapp_window_closed | 409 | no | free text outside the 24 h window |
| template_unavailable | 503 | no | template missing / not approved |
| internal_error | 500 | yes | never carries details |

## 6. What is stored (exactly)
One table, `usage_counters(tenant_id, endpoint, period, period_start, count)`: counters per store, service and minute/day/month. Nothing else:
no token, device id, IP address, recipient, message text, subject, image, provider message id, or bill data. `python -m cloud_gateway prune` deletes rows older than 100 days.
The providers themselves (Google, Resend, Meta) of course receive the content they are asked to process; that is the same as the cloud product today.

## 7. Limits (defaults are a PROPOSAL; one default for every store)
Counted in units the provider accepted: a failed provider call and a skipped e-mail are refunded (day and month; the minute window is not).
| service | per minute | per day | per month |
|---|---|---|---|
| bill_scan | 6 | 30 | 600 |
| email | 30 | 300 | 6000 |
| whatsapp | 30 | 200 | 4000 |
Change all with `GATEWAY_LIMITS_JSON`, one store with `GATEWAY_TENANT_LIMITS_JSON` (`{"CL-XXXX": {"bill_scan": [6, 60, 1200]}}`). Per-plan limits are NOT built (the token carries `plan`, so adding them later is one lookup).
Failed authentications are throttled per client address (default 30 per minute, in memory per process; the load balancer / WAF rate rule is the real defence on AWS).

## 8. Logging
One line per request: request id, method, path, status, milliseconds; one per service call: request id, tenant id, service, ok / error code. Never: tokens, keys, addresses, message text, images, IPs.
A redaction filter (bearer tokens, token-shaped strings, Google/Resend/Meta key shapes, long base64, the exact secret values this process holds, tracebacks reduced to the exception type) is a second wall; a test switches it off and proves the lines are clean by construction.

## 9. Configuration (environment only, prefix GATEWAY_)
`ENV` (dev|test|prod, default prod; a prod gateway refuses a dev key file), `DATABASE_URL`, `PUBLIC_KEYS_FILE` (default keys/license_public_keys.json), `TOKEN_MAX_AGE_HOURS` (72), `DENYLIST_FILE`, `TRUST_PROXY_HOPS`, `AUTH_FAIL_PER_MIN_PER_IP`,
`LIMITS_JSON`, `TENANT_LIMITS_JSON`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_MODELS`, `GEMINI_FALLBACK_MODELS`, `GEMINI_THINKING`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_OUTPUT_TOKENS`,
`RESEND_API_KEY`, `EMAIL_ENABLED`, `EMAIL_DRY_RUN`, `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME`, `EMAIL_TEST_RECIPIENTS`, `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_SENDERS_JSON`,
`WHATSAPP_TEMPLATES_JSON`, `WHATSAPP_GRAPH_VERSION`, `WHATSAPP_DRY_RUN`, `DOCS`. Secrets come from the environment / AWS Secrets Manager, never from a file in the repo.

## 10. WhatsApp templates the owner must get approved in Meta Business Manager (NOT DONE)
Category UTILITY, language `en` (add `en`/`hi` variants later). Suggested bodies:
* `medverse_invoice`: `Hello, your bill {{2}} from {{1}} for {{3}} is ready. Thank you for shopping with us.`
* `medverse_payment_reminder`: `Hello {{2}}, a gentle reminder from {{1}}: {{3}} is pending. Please pay at your earliest convenience.`
Until they are approved the gateway answers `template_unavailable` and the desktop shows "The WhatsApp message template is not available yet."
