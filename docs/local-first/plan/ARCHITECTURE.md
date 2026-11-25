# ARCHITECTURE - Medverse Local-First (current vs target)

Written in step S1 (documentation only, 10 Nov 2026). Sources: repo_s0b_local_first.zip (alembic head 0023, 58 tables), PLAN.md, DECISIONS.md. Everything under "Current" was read in the code. Everything under "Target" is a design, not built; items with a number are **proposed** and are confirmed or changed in the step named next to them. Diagrams are mermaid (they render on GitHub and in VS Code with a mermaid extension).

## 1. Current architecture (verified)

```mermaid
flowchart LR
  subgraph Browsers["Browsers (3 portals, one SPA)"]
    C["Client portal"]
    SA["Super Admin /superadmin"]
    SX["Sales Exec /sales"]
    PUB["Public storefront + custom sites + marketing site"]
  end
  subgraph Server["Cloud host (Procfile)"]
    API["uvicorn x4 workers: FastAPI app.main"]
    W["worker: python -m app.worker"]
  end
  PG[("PostgreSQL: 58 tables, every business row has client_id")]
  R[("Redis: rate limit storage")]
  Gem["Gemini: bill scan OCR"]
  Res["Resend: email"]
  Meta["Meta: WhatsApp webhook and send"]
  C --> API
  SA --> API
  SX --> API
  PUB --> API
  API --> PG
  API --> R
  W --> PG
  API --> Gem
  W --> Res
  API --> Res
  Meta --> API
```

| Fact | Where verified |
|---|---|
| One FastAPI app registers 39 routers unconditionally; two gateway middlewares (custom site, marketing site) | `backend/app/main.py` |
| Multi-tenant: `client_id` on every business table, `TenantScope`/`scoped()` enforce it | `core/tenancy.py`, models |
| Three cookie sessions (`client_session`, `sales_session`, `sa_session`), signed with `SECRET_KEY`, stateless (no session table) | `core/session.py` |
| CSRF = signed double-submit cookie, switched off only in APP_ENV=testing | `core/csrf.py` |
| Idle timeout 30 min, absolute lifetime 8 h; Super Admin "force logout" via `clients.force_logout_after` | `config.py`, `core/deps.py` |
| Expired or suspended shop = read-only on POST/PUT/PATCH/DELETE | `core/deps.py` |
| Production refuses to start without Redis unless `ALLOW_MEMORY_RATELIMIT=true` | `main.py _check_production_guards` |
| `Secure` cookie whenever APP_ENV is not development/testing | `config.py cookie_secure` |
| Invoice numbers `INV-YYYYMMDD-NNNN` from the newest row, protected only by the shop-row lock | `core/billing.py`, `routers/sales.py` |
| Background worker polls every 30 s: reminders and website builds, `FOR UPDATE SKIP LOCKED` | `app/worker.py` |
| Existing offline path: one uvicorn on 127.0.0.1:8000 (`-Lan` = 0.0.0.0), needs Python, pip, hand-written `.env`, existing PostgreSQL | `run_offline.ps1` |
| Alembic: 23 revisions as `.py` files on disk, run by CLI | `backend/alembic/versions` |
| Dev servers: backend 8000, Vite 5173 | `README`/`vite.config.ts` |

## 2. Target architecture: one installer, five deploy modes

`DEPLOY_MODE` = `cloud` (default, today's behaviour, byte-for-byte compatible) | `single` | `lan_server` | `lan_client` | `sync`.

```mermaid
flowchart TB
  I["Medverse_Setup.exe (one file: fresh install and upgrade)"]
  I --> A["Mode A: Single PC"]
  I --> B1["Mode B: LAN Server"]
  I --> B2["Mode B: LAN Client"]
  I --> C["Mode C: Independent PC + Cloud Sync"]
  A --- N1["Service + PostgreSQL + backend + launcher"]
  B1 --- N2["Same as A, bound to the LAN, HTTPS, firewall rule"]
  B2 --- N3["Launcher only: no backend, no database"]
  C --- N4["Same as A + device id + sync agent"]
  SaaS["Cloud SaaS (unchanged, DEPLOY_MODE=cloud)"]
```

What every desktop mode shares (D1, D2, D6): bundled PostgreSQL 16 bound to 127.0.0.1, the same Alembic chain, one uvicorn process, SaaS-only routers not registered, customer data under `%ProgramData%\Medverse`, no API keys on the PC.

### 2a. Mode A: Single PC

```mermaid
flowchart LR
  L["Launcher: WebView2 window or default browser"] -->|"http://127.0.0.1:8470"| API["medverse_service: uvicorn, 1 process, client portal only"]
  API --> PGM["pg_manager: initdb, start, stop, backup"]
  PGM --> PG[("PostgreSQL 16 on 127.0.0.1:54329, data in ProgramData")]
  API --> PG
  API -.->|"HTTPS, optional"| LIC["Licence server"]
  API -.->|"HTTPS, optional"| GW["Cloud gateway: OCR, email, WhatsApp"]
  UPD["Updater (separate exe)"] -.->|"HTTPS"| REL["Release host: S3 + CloudFront"]
```

Internet is needed only for licence refresh, updates and the optional gateway features. Billing never calls any of them.

### 2b. Mode B: LAN (server + clients)

```mermaid
flowchart LR
  subgraph ServerPC["Server PC (service runs with nobody logged in)"]
    SVC["medverse_service: HTTPS on 0.0.0.0:8443"]
    PG[("PostgreSQL on 127.0.0.1 only")]
    CA["Local CA + server certificate"]
    SVC --> PG
    SVC --- CA
  end
  subgraph Clients["Client PCs (launcher only)"]
    C1["Client 1: launcher + trusted CA"]
    C2["Client 2: launcher + trusted CA"]
  end
  C1 -->|"HTTPS, Private network profile, local subnet"| SVC
  C2 -->|"HTTPS"| SVC
  C1 -.->|"discovery: UDP broadcast or mDNS, or typed hostname"| SVC
```

Clients run no backend and no database. They store the server address, test it, show a connection banner, retry with backoff, and refuse to save while disconnected (never queue, never fake a save). Money-writing endpoints accept an `Idempotency-Key` so a retry after a dropped connection cannot create a second bill (S4a/S4b). Ethernet and Wi-Fi are the same thing to the app.

### 2c. Mode C: independent PCs + Cloud Sync

```mermaid
flowchart LR
  subgraph PCA["PC A (full Mode A install, device A)"]
    DBA[("PostgreSQL A")]
    OA["sync_outbox / sync_inbox"]
    AGA["sync agent"]
    DBA --- OA --- AGA
  end
  subgraph PCB["PC B (device B)"]
    DBB[("PostgreSQL B")]
    OB["sync_outbox / sync_inbox"]
    AGB["sync agent"]
    DBB --- OB --- AGB
  end
  subgraph Cloud["AWS"]
    LS["Licence server"]
    SS["Sync server: per-tenant ordered event log"]
    GW["Cloud gateway"]
  end
  AGA -->|"push events, pull since cursor"| SS
  AGB --> SS
  AGA -.-> LS
  AGB -.-> LS
```

Devices never talk to each other. The sync server takes the tenant id only from the licence-signed token, never from the request body. Stock is applied only by adding ledger movements; counters are recomputed (D4). Details: DATA_CATEGORIES.md.

## 3. Folder layout (proposed; confirmed in S2c/S3c)

```
C:\Program Files\Medverse\                 read-only for users; replaced by every install/upgrade
  app\                                     Nuitka standalone build (medverse_service.exe, DLLs, frontend\dist, Alembic revisions or compiled)
  postgres\                                bundled PostgreSQL 16 binaries (not on LAN Client installs)
  launcher\                                launcher exe (all modes)
  updater\                                 updater exe (separate program)
  tools\                                   service wrapper (WinSW/NSSM, S2c decision)
  version.json                             app version, schema revision, build hash
C:\ProgramData\Medverse\                   customer data; NEVER removed by uninstall or update unless the owner ticks a clearly worded box
  config\                                  medverse.env (non-secret mode settings), client.json (LAN client: server address),
                                           secrets (SECRET_KEY, DB password): ACL = SYSTEM + Administrators + service account only
  data\pg\                                 PostgreSQL data directory
  license\                                 signed licence file, last-seen trusted time
  backups\                                 pg_dump files, retention policy
  logs\                                    service, postgres, updater, installer logs (no secrets)
  certs\                                   LAN CA + server cert (CA private key ACL protected)
  updates\                                 downloaded installers, previous app folder kept for rollback
```

Rules: the updater never touches `ProgramData` data/config/license/backups; rollback is "restore previous app folder + pre-update dump", never Alembic downgrade (R11). Service account is non-admin (D1).

## 4. Port list

| Port | Protocol | Used by | Bind | Status |
|---|---|---|---|---|
| 8000 | HTTP | backend today (dev, `run_offline`) | 127.0.0.1, or 0.0.0.0 with `-Lan` | current |
| 5173 | HTTP | Vite dev server | localhost | current (dev only) |
| 5432 | TCP | PostgreSQL in cloud/dev | per host | current |
| `$PORT` | HTTP | Procfile cloud host | 0.0.0.0 | current |
| 6379 | TCP | Redis (cloud rate limit) | per host | current |
| 8470 | HTTP | Single PC app | **127.0.0.1 only** | proposed (S2a/S2c) |
| 8443 | HTTPS | LAN Server app | LAN interface, Private profile, local subnet only | proposed (S4a) |
| 54329 | TCP | bundled PostgreSQL | **127.0.0.1 only**, never in a firewall rule | proposed (S2b) |
| 5353 UDP (mDNS) or a custom UDP port | UDP | LAN discovery | local subnet | open: S4a picks one; manual hostname/IP always works |
| 443 outbound | HTTPS | licence, sync, gateway, updates | outbound only | proposed |

Only the one app port (8443 in LAN mode) is ever exposed to the network. A test or script in S4a must prove 54329 is unreachable from another PC.

## 5. Trust boundaries

```mermaid
flowchart TB
  subgraph TB0["Customer PC: Program Files (read-only for users)"]
    EXE["service exe, launcher, updater"]
  end
  subgraph TB1["Customer PC: ProgramData (ACL: SYSTEM, Administrators, service account)"]
    SEC["SECRET_KEY, DB password, CA private key, licence file"]
    DB[("PostgreSQL data")]
  end
  BR["Browser or WebView2"]
  LANPC["Other PC on the shop network"]
  CLOUD["Cloud: licence, sync, gateway, releases"]
  BR -->|"B1 cookie + CSRF"| EXE
  LANPC -->|"B2 HTTPS, untrusted Wi-Fi possible"| EXE
  EXE -->|"B3 loopback + password"| DB
  EXE -->|"B4 signed tokens, tenant id from token only"| CLOUD
  CLOUD -->|"B5 signed manifest + SHA-256 + Authenticode"| EXE
```

| ID | Boundary | What protects it | Main residual risk |
|---|---|---|---|
| B1 | Browser to backend | HttpOnly signed session cookie, CSRF token, per-portal cookie names, CSP, security headers (`main.py`) | Camera/mic and jsdelivr allowances in CSP are stale (section 9) |
| B2 | LAN client to server | HTTPS with local CA (D3), firewall scope Private + local subnet, existing user/role permissions, idle timeout, Idempotency-Key | Shop Wi-Fi is not trusted; stolen CA key; a Public network profile silently disables the rule |
| B3 | Backend to PostgreSQL | 127.0.0.1 only, random password in ACL file, dedicated port | Local admin can read the data directory (accepted: they own the PC) |
| B4 | Desktop to cloud | Ed25519-signed licence, device binding, tenant id only from token, per-tenant quotas, no vendor API keys on the PC | Replay, clock rollback, device cloning (S3b, S8a) |
| B5 | Cloud to updater | Separate update signing key, SHA-256, manifest signature, Authenticode check, backup before install | Update key compromise = code execution on every install (D7) |
| B6 | Installer and service privileges | Install as admin, service as non-admin virtual account, Program Files not writable by users | Antivirus/SmartScreen on unsigned builds (R2) |
| B7 | Device to device | None: devices never connect directly in Mode C | none |

Anything compiled with Nuitka is protected against casual reading only, not against a determined attacker. JavaScript always reaches the browser (PLAN.md section 2).

## 6. Data flow of a sale, per mode

The sale code path is verified in `routers/sales.py create_sale`: permission `billing.create` -> active branch resolved (`X-Branch-Id`, must be allowed and active) -> **lock the shop's `clients` row** (D25/K4; no-op on SQLite) -> per line: lock product (`with_for_update`, request order), check this branch's stock -> `generate_invoice_no` -> insert `sales` -> insert `sale_payments` for split payments -> per line: FEFO batch consumption (`consume_batches_fefo`), insert `sale_items`, `bs.change` (decrements `branch_stock.qty` AND `products.stock_qty`) -> one `commit`. On any error: rollback (which also releases the shop lock). Lock order: clients -> products -> batches. (Open risk from S0b: `refunds.py` takes BranchStock before ProductBatch; harmless under the Product lock, to be tested on PostgreSQL in S4c.)

### 6a. Cloud (today) and Single PC (same flow)

```mermaid
sequenceDiagram
  participant UI as Browser
  participant API as FastAPI
  participant DB as PostgreSQL
  UI->>API: POST /api/sales (cookie + X-CSRF-Token)
  API->>DB: BEGIN, lock clients row, lock products
  API->>DB: INSERT sale (INV-YYYYMMDD-NNNN), payments, items
  API->>DB: FEFO: batches.qty_remaining, branch_stock.qty, products.stock_qty
  API->>DB: COMMIT
  API-->>UI: sale_id, invoice_no
```

Single PC differs from Cloud only in where it runs (loopback HTTP, one process, bundled PostgreSQL) and what is switched off. Power cut mid-sale: the transaction is atomic, so the bill either exists completely or not at all; PostgreSQL recovers on restart (fsync on, R3).

### 6b. LAN

```mermaid
sequenceDiagram
  participant CL as Client PC launcher
  participant SV as Server service
  participant DB as PostgreSQL (server only)
  CL->>SV: POST /api/sales + Idempotency-Key (HTTPS)
  SV->>DB: same transaction as 6a
  DB-->>SV: committed
  SV-->>CL: sale_id, invoice_no
  Note over CL,SV: Network drops after commit: client retries with the SAME key, server returns the ORIGINAL result, no second bill
  Note over CL,SV: Server unreachable: client blocks the save with a clear message, nothing is queued
```

Several billers at once are serialised per shop by the same `clients` row lock, so `INV-` numbers stay unique and gap-free. This is the first time those lock paths run with real concurrency on PostgreSQL; S4c proves it. Idempotency-Key does not exist yet (added in S4a).

### 6c. Cloud Sync

```mermaid
sequenceDiagram
  participant UI as Browser on PC A
  participant A as Backend A + PostgreSQL A
  participant S as Sync server
  participant B as Backend B + PostgreSQL B
  UI->>A: POST /api/sales (works offline)
  A->>A: one transaction: sale INV-A-YYYYMMDD-0001, items, payments, inventory_movements (-qty), sync_outbox event
  A-->>UI: saved
  Note over A,S: when online (timer, reconnect, Sync now)
  A->>S: push events (batch, idempotent by event_uuid)
  S-->>A: ack + cursor
  B->>S: pull events since cursor
  S-->>B: sale.created from A
  B->>B: apply once (event_uuid in sync_inbox): insert sale by sync_uuid, add movements, recompute stock counters
```

If both devices sell the last unit while offline, both sales stay; stock goes negative after the merge; a row in `sync_conflicts` is raised and the owner posts an adjustment (never silently clamped). Crash during push, apply or pull must leave a consistent database and resume from the last acknowledged cursor (S5e).

## 7. Configuration and startup (what changes in S2a to S2c)

| Today (`config.py`) | Desktop target |
|---|---|
| Crashes at import without `SECRET_KEY` and `DATABASE_URL`; loads `backend/.env` relative to the source folder (`BASE_DIR`) | Load the env file from `%ProgramData%\Medverse\config` when `DEPLOY_MODE != cloud`; generate and persist `SECRET_KEY` on first run; cloud keeps `backend/.env` |
| `cookie_secure = not debug` | Per mode per D3 |
| Rate limiting needs Redis in production | In-memory allowed in desktop modes, one uvicorn worker |
| `main.py` registers everything | Route set chosen by `DEPLOY_MODE`; cloud route list unchanged and proven by a test |
| `/healthz` = `SELECT 1` | Add database status and app version, no secrets |
| Alembic via CLI | Called from Python on start, backup first; revision files shipped as data (S2d decides) |

## 8. First-run provisioning (not covered by PLAN.md)

A desktop install has no Super Admin to create the shop. `core/provisioning.py` already creates, in one transaction, the Client, the four roles (Owner, Manager, Cashier, Worker), all permissions, the Owner user, the default branch "Main Store" (code MAIN) and a platform audit row. The first-run wizard (S3b/S3c) reuses it for exactly one local shop, with `client_code` equal to the licence tenant id. Consequences: one install = one `clients` row = one licence tenant; extra physical shops are branches (`max_branches`), not extra tenants (open question Q6).

## 9. Findings that correct or extend PLAN.md (found while writing S1)

1. **CSP**: PLAN.md says `connect-src 'self'`. The real policy also allows `https://cdn.jsdelivr.net` in script, style, font, connect and worker sources ('wasm-unsafe-eval' for Tesseract). A search of `frontend/src` and `index.html` found no reference to jsdelivr, so these allowances look unused. Tighten in S2e if confirmed.
2. **Camera/microphone**: `Permissions-Policy` allows camera and microphone and a code comment says OCR scanner and voice billing need them, but `frontend/src` has no `getUserMedia` or speech code. HTTP on a LAN is therefore not breaking a feature today (it would if such a feature is added; secure context is required).
3. **Sessions are stateless signed cookies.** S4a asks for "a list of active sessions/devices for the owner, and logout-all". There is nothing to list today. Options: a new additive `user_sessions` table (id in the cookie), or only `force_logout_after` (already exists, logs out everyone). Needs a decision at S4a (Q12).
4. **Refunds are rows in `sales`** (REF- numbers), not a table; D9's word "refunds" means those rows.
5. **JSON backup is incomplete** (see D1). Desktop backup must be `pg_dump`.
6. **Default branch MAIN is created lazily on every install** (`ensure_default_branch`): two independent PCs both create it; sync must map them to one identity.
7. **Invoice date vs sale time**: invoice prefix uses the server-local date, `sale_date` is UTC. Across midnight in a non-UTC timezone these disagree (R9); Cloud Sync needs UTC everywhere.
8. **HSTS** is sent whenever not in debug (`includeSubDomains`, 1 year). Harmless on the cloud; sticky and risky for a LAN hostname (D3).
9. **`branch_stock.mismatches()`** already exists and is the natural seed of the S5a ledger-vs-counter integrity check.
10. **No existing code reads `DEPLOY_MODE`** (grep of backend/app finds none), so S2a introduces it from scratch.

## 10. Open questions (owner), with the recommended default

Nothing below blocks writing code for S2a except Q1. Each has a default that will be used if no answer is given.

| ID | Question | Needed before | Recommended default |
|---|---|---|---|
| Q1 | Confirm D1 to D10 as accepted (the S1 prompt fields were blank). | **S2a** | Accept all |
| Q2 | Code-signing certificate: bought, planned, or not yet? OV or EV (EV usually needs a hardware token)? | S3c (affects S2d Defender notes) | Not yet: build unsigned, expect SmartScreen warnings |
| Q3 | AWS region and domain names for licence/sync/downloads? | S3a deployment notes | Pick the region closest to your customers; one domain with sub-domains |
| Q4 | Windows test PC/VM: your own PC is enough through S2d. A clean Windows 10/11 VM is needed from S3c; two extra PCs from S4a. Which do you have? | S2b (own PC), S3c, S4a | Own PC now, VM before S3c |
| Q5 | Do existing cloud customers stay on the SaaS until optional Phase 9? | S9 (D10 assumes yes) | Yes |
| Q6 | Licence unit: one licence = one shop (one `clients` row); several physical shops = branches? Do LAN client PCs count against the licence's device limit? | S3a | One licence = one shop; LAN clients do not count, only server/standalone devices |
| Q7 | In Cloud Sync, must staff logins be the same on every PC? (If yes, users and roles sync and password hashes travel through the cloud.) | S5a | No: local-only in v1 |
| Q8 | Should the owner see all devices' audit trail in one place? | S5a | No (v1) |
| Q9 | Sync the customer email opt-out so a customer who opts out on one PC is never emailed from another? | S5a | Yes, sticky |
| Q10 | In Cloud Sync may two PCs work in the SAME branch (they will share stock and can oversell offline)? | S5a | Allowed, oversell reported as a conflict |
| Q11 | Inbound WhatsApp bot in desktop modes needs a public webhook: disable, or mirror selected stock to the cloud? | S3d (ADR) | Disable in desktop v1 |
| Q12 | LAN "active sessions / logout all" (S4a): new session table, or only the existing force-logout? | S4a | New additive `user_sessions` table |
| Q13 | Does your tax advisor require one gap-free invoice series per shop? If yes, device-prefixed numbers (D5) are not enough in Cloud Sync. | S5d | Device-prefixed numbers are acceptable |

Not questions but assumptions recorded: product and folder name `Medverse`; proposed ports in section 4; a non-admin virtual service account; PostgreSQL 16 Windows binaries are downloaded by the owner for S2b.
