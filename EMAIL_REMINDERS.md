# Email invoices + payment reminders

Backend: `backend/app/routers/notifications.py`, `core/email_provider.py`, `core/email_render.py`, `core/outstanding.py`, `core/reminders.py`, `app/worker.py`.
Frontend: Billing invoice screen -> **Email** button; navbar **Reminders** tab. Migration: `0007_email_reminders` (6 new tables, nothing existing is touched).

## What was assumed / decided (the repo had no answer)
| Topic | Decision |
|---|---|
| Customer e-mail | `customers` has no email column and bill-only customers have no row at all, so e-mail lives in `customer_contacts` (exact `sales.customer_phone` string). Edit it in Reminders -> Outstanding customers ("edit") or when emailing a bill ("Save this address to the customer"). |
| Invoice PDF | The app had no server-side PDF (the invoice screen prints from the browser). `build_invoice_pdf` (reportlab) makes one. Built-in PDF fonts: ₹ shows as `Rs.`, Devanagari item names show as `?` in the PDF only (the HTML mail is fine). |
| Due date | Bills have none: due = bill date + **credit days** (Reminders -> Automation; default 0). |
| Outstanding | Never stored. `core/outstanding.py`: same rule as Ledger (bills with grand_total > 0, refunds not netted); paid = max(sum of payments, amount_paid). Re-checked right before every send. |
| Queue | The database is the queue (no Redis / Celery). Separate process: `python -m app.worker` (Procfile `worker:`). Rows are claimed with `FOR UPDATE SKIP LOCKED`; no DB transaction is open during the Resend call; provider idempotency keys; exponential backoff; failed rows are retryable. |
| Language | One language per shop (en / hi) - no per-customer language exists. |
| WhatsApp channel for reminders | Reuses the same rules as send-invoice (24 h window, daily limit). Outside the window the row is **skipped** with the reason shown (no template messages exist in the repo). |
| Permissions | New module `Notifications`: `view`, `invoice_email`, `send`, `manage`. Owner has all. Existing roles need them ticked (Employees & Roles) after running the seed script. Existing Billing permissions are untouched. |

## Setup
1. `pip install -r backend/requirements.txt` (adds `reportlab`, `tzdata`) and `alembic upgrade head`.
2. Resend: verify your domain, create an API key. In `backend/.env` (see `.env.example`): `EMAIL_ENABLED=true`, `RESEND_API_KEY`, `EMAIL_FROM_ADDRESS`, `EMAIL_FROM_NAME`, optional `EMAIL_REPLY_TO`.
3. Webhook (delivered / bounced / complained): Resend -> Webhooks -> `https://<domain>/api/email/webhook`, events `email.delivered`, `email.bounced`, `email.complained`, `email.failed`; put the signing secret in `RESEND_WEBHOOK_SECRET`. `PUBLIC_BASE_URL` enables the unsubscribe link.
4. Start the worker next to the web app: `cd backend && python -m app.worker` (Render/Heroku: the `worker:` Procfile line). Without it bulk / scheduled / automatic messages stay queued.
5. Permissions: re-run the seed (same way the `doctor.*` permissions were rolled out), then tick Notifications in Employees & Roles.

## Safe testing (cannot mail real customers)
- `APP_ENV` not `production`, or `EMAIL_TEST_RECIPIENTS=you@gmail.com` set -> only those addresses can receive mail; every other recipient is recorded as **skipped (sandbox)**.
- `EMAIL_DRY_RUN=true` -> nothing is sent, everything is recorded as skipped.
- Local: Reminders -> Dashboard -> "Send test", then email a bill to yourself. Bulk: create bills for 2-3 customers whose e-mail is yours, **Send to selected**, run `python -m app.worker --once` (or `POST /api/reminders/run-now` when DEBUG=true).
- Tests: `cd backend && pytest tests/test_email_reminders.py`.

## Merge note (website builder branch)
This feature was merged on top of the website builder (storefront). Its migration was renumbered to `0009_email_reminders`
(chain: 0006 -> 0007 storefront -> 0008 storefront photos -> 0009 email). Run `alembic upgrade head` once; `alembic current` must show `0009 (head)`.
