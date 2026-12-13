# Documentation index (Medverse / pharmacy billing)

One place to find things. The code of each project keeps its own README and API documents next to it; this index links to them.
Full list of every document, its old path and its type: [INVENTORY.md](INVENTORY.md). Link check: `python scripts/check_doc_links.py` (from the repo root).

**Live desktop licensing and marketing deployment (13 December 2026):** [CLOUDFLARE_DESKTOP_PILOT.md](local-first/runbooks/CLOUDFLARE_DESKTOP_PILOT.md) is the current operator handover for Windows 1.0.8, Workers + D1, Pages, release publishing, external backups and migration to another account/provider. Use this before the older local-pilot instructions when working on the live deployment.

For a new AI or developer session, start with this file and name the product and task. For Windows setup, open [WINDOWS_PILOT.md](local-first/runbooks/WINDOWS_PILOT.md) for the local build, clean install and troubleshooting, or [RELEASE_HOWTO.md](local-first/runbooks/RELEASE_HOWTO.md) for a customer release. Use the scripts and configuration in the current checkout to verify commands and requirements. Keep credentials and private keys outside any shared checkout.

## Which project is which
| Project | Folder | What it is |
|---|---|---|
| Cloud SaaS (the billing product as hosted) | `backend/`, `frontend/`, `website/`, `Procfile` | FastAPI + React multi-tenant app; marketing site in `website/` |
| Desktop product (local-first) | `backend/app/desktop/`, `backend/app/licensing/`, `backend/app/sync/`, `installer/` | same backend run with `DEPLOY_MODE` single / lan_server / lan_client / sync |
| Desktop licence service and operator dashboard | `license-worker/`, `admin-dashboard/`; older Python implementation in `license-server/` | Current live service uses Cloudflare Workers + D1; Python server is a separate implementation |
| Cloud gateway | `cloud-gateway/` | separate project (D11): OCR, email, WhatsApp for the desktop product |
| Sync server | `sync-server/` | separate project (D13): cloud sync |

## Who reads what, and when
| You are | Start here | Then |
|---|---|---|
| Owner | [local-first/status/PROGRESS.md](local-first/status/PROGRESS.md) (one screen) | [PENDING_MANUAL_TESTS.md](local-first/status/PENDING_MANUAL_TESTS.md) (what only you can run), [OPEN_ISSUES.md](local-first/status/OPEN_ISSUES.md), [DECISIONS.md](local-first/decisions/DECISIONS.md) (approvals), [SYNC_RISKS.md](local-first/risks/SYNC_RISKS.md) |
| Developer (starting work) | [local-first/README.md](local-first/README.md) (reading order) | [RUN_LOCAL.md](local-first/runbooks/RUN_LOCAL.md), [ARCHITECTURE.md](local-first/plan/ARCHITECTURE.md), [TEST_MATRIX.md](local-first/testing/TEST_MATRIX.md), [SYNC_EVENTS.md](local-first/sync/SYNC_EVENTS.md) |
| Developer (cloud SaaS) | [cloud-saas/README.md](cloud-saas/README.md) | [PROJECT_DOCS.md](cloud-saas/PROJECT_DOCS.md), [PERMISSION_AUDIT.md](cloud-saas/PERMISSION_AUDIT.md) |
| Support | [WHATSAPP_TROUBLESHOOTING.md](cloud-saas/whatsapp/WHATSAPP_TROUBLESHOOTING.md) (Hinglish, day-to-day checklist) | [LAN_RUNBOOK.md](local-first/runbooks/LAN_RUNBOOK.md) (second PC on the shop network), [EMAIL_REMINDERS.md](cloud-saas/EMAIL_REMINDERS.md) |

## Documents that stay next to their code
- `backend/README.md`, `frontend/README.md`, `website/README.md`, `installer/README.md`
- Licence server: [README](../license-server/README.md), [API_CONTRACT](../license-server/docs/API_CONTRACT.md), [KEYS_AND_ROTATION](../license-server/docs/KEYS_AND_ROTATION.md), [AWS_DEPLOYMENT](../license-server/docs/AWS_DEPLOYMENT.md)
- Sync server: [README](../sync-server/README.md), [API_CONTRACT](../sync-server/docs/API_CONTRACT.md), [AWS_DEPLOYMENT](../sync-server/docs/AWS_DEPLOYMENT.md)
- Cloud gateway: [README](../cloud-gateway/README.md), [API_CONTRACT](../cloud-gateway/docs/API_CONTRACT.md)

## Folders
- [local-first/](local-first/README.md): the desktop / LAN / sync programme (plan, decisions, status, history, testing, risks, sync, runbooks)
- [cloud-saas/](cloud-saas/README.md): documents of the hosted product (website builder, WhatsApp, email, permissions, Flask-to-FastAPI migration history)
- [legacy/](legacy/README.md): superseded copies, kept unchanged
