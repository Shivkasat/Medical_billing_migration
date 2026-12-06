# Medverse Gmail integration

## Application setup

The shared billing backend owns OAuth, credentials, quota, policy and submission history. The cloud web process handles the HTTPS callback. A Windows Single PC or LAN Server service opens a temporary OAuth listener on loopback and the launcher opens Google in the system browser. LAN clients use the host's billing service, queue and Gmail account. Connect or reconnect from the host itself.

The current UI is **Payment reminders → Dashboard → Email configuration**. Select **Connect Gmail**, choose the account and consent to send mail. Use the existing test email field on the same page. Enable **Automatically email new invoices to saved customer addresses** to queue invoices after billing completes. Automatic sending skips missing addresses and contacts that opted out. The pharmacy owner supplies their Google consent. The Medverse administrator configures Google OAuth once for the product.

The account is shared across the pharmacy's branches. The dashboard shows the address, connection date, rolling daily and UTC calendar monthly usage, and remaining allowance. Existing history shows invoice and reminder activity. Gmail submission only confirms that Google accepted the API request.

In the cloud Super Admin, open **Clients → select client → Email Management**. The controls govern Gmail availability, daily and monthly limits, manual and bulk sending, automatic reminders, invoice and reminder categories, and attachment size. They apply without redeployment. The current provider sends to a single recipient per message. Desktop uses the local default policy. Signed licence delivery of cloud policy overrides remains unimplemented.

## Google Cloud administrator setup

1. Create a development Google Cloud project for Medverse, enable the Gmail API and configure Google Auth Platform branding, support contact and developer contact. For pharmacies outside one Google Workspace organization use an External audience. In Testing, register controlled test users.
2. Add `openid`, `email` and `https://www.googleapis.com/auth/gmail.send`. The first two identify the verified account. The sending scope is sensitive and allows sending mail. Medverse does not request inbox access. [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes)
3. Create a **Web application** OAuth client. Register the exact public HTTPS URL `https://<billing-host>/api/email/gmail/callback`. Use the same billing hostname for the dashboard session and callback. [Google web authorization](https://developers.google.com/workspace/gmail/api/auth/web-server)
4. Create a separate **Desktop app** OAuth client for the Windows product. The host process uses an ephemeral redirect such as `http://127.0.0.1:<port>/oauth/gmail`, PKCE S256 and a random, single-use state. [Google desktop authorization](https://developers.google.com/identity/protocols/oauth2/native-app)
5. Before enrolling customers, configure a production project, verify owned domains, publish the app homepage, privacy policy and terms, and submit sensitive-scope verification with the consent and sending flow. Configure quotas and monitoring in the Google project. Test users and Testing grants are for staging. Review the current testing limits and expiration rules before production. [Verification procedure](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification) · [Google OAuth policies](https://developers.google.com/identity/protocols/oauth2/policies)

## Configuration and deployment

Apply Alembic `0028` from `backend` with `alembic upgrade head` in the cloud environment. The migration adds the Gmail connection, authorization state, policy and submission tables, and the invoice queue fields on `notification_logs`. The normal Windows service migrates the local database when the updated desktop release starts. Back up the database first. Downgrade drops the new Gmail records and queue fields.

| Setting | Where to provide it | Purpose |
| --- | --- | --- |
| `GMAIL_WEB_CLIENT_ID` | Cloud web and worker environment | Google Web application client ID |
| `GMAIL_WEB_CLIENT_SECRET` | Cloud secret manager, web and worker | Confidential web credential |
| `GMAIL_WEB_REDIRECT_URI` | Cloud web and worker environment | Exact registered HTTPS callback |
| `GMAIL_TOKEN_ENCRYPTION_KEY` | Cloud secret manager, web and worker | Stable Fernet key for refresh tokens and PKCE state |
| `GMAIL_DESKTOP_CLIENT_ID`, `GMAIL_DESKTOP_CLIENT_SECRET` | Windows service configuration maintained by Medverse | Installed application OAuth client values. These are public-client metadata and do not authenticate the Windows installation. |
| `EMAIL_ENABLED` | Cloud web/worker or Windows service | Set `true` to send |
| `EMAIL_DRY_RUN` | Same runtime | Dry-run safeguard for Gmail and the existing cloud email provider. |
| `GMAIL_TEST_RECIPIENTS` | Cloud web/worker or Windows service | Optional Gmail-only allowlist. Non-production Gmail sends require it. |
| `EMAIL_TEST_RECIPIENTS` | Resend runtime | Legacy Resend allowlist. Gmail uses its own setting. On the 1.0.2 Windows pilot, remove this legacy line from the local service configuration to allow Gmail to send to customer addresses. The managed Resend gateway keeps its own configuration. |

Generate the cloud Fernet key in a trusted administrator session with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and save it in the deployment secret manager. Preserve it across restarts and backups. Reconnect accounts if the encryption key is lost. Google Web client secrets and the Fernet key must stay out of the desktop build. Windows refresh tokens are protected using DPAPI for the service identity. A restore to a different Windows service identity or PC may require reconnecting Gmail.

Deploy both the cloud web process and the existing `app.worker` and rebuild the React frontend. Keep OAuth callback query parameters out of reverse-proxy, hosting and monitoring logs. Uvicorn filters the app's callback access log. Keep token request and response bodies out of tracing. For Windows, rebuild the launcher, service and installer with a new version using [WINDOWS_PILOT.md](../local-first/runbooks/WINDOWS_PILOT.md). Install the new build and configure the desktop client values on the service host. Test using an enrolled Google test account and a controlled recipient before enabling real recipients.

## Delivery, quotas and troubleshooting

- Default allowances are **400 cloud** and **100 desktop**, per verified Google account over a rolling 24 hours on the same Medverse database. PostgreSQL serializes reservations by Google account, including requests from different branches or tenants sharing that account in the database. Separate desktop databases and cloud deployments cannot coordinate a combined allowance. Google still enforces its independent quota. [Gmail API error handling](https://developers.google.com/workspace/gmail/api/guides/handle-errors)
- Manual Gmail invoice sends reuse the durable notification queue. The existing worker renders the current invoice PDF and submits it out of band. Existing reminder campaigns also route through Gmail. Retryable failures before submission or an explicit `429` use the existing bounded retry policy. If a submission times out or Google may already have accepted it, the reservation stays consumed and the worker reports an uncertain result. Check Gmail Sent before taking further action. No paid provider is selected automatically for a tenant that has chosen Gmail.
- After disconnect, the local encrypted refresh credential is cleared. Medverse attempts Google revocation when the same Google identity has no other active connection in that database. Google may refuse or be unreachable. The account holder can remove access from their Google account. Connect again if the refresh grant expires or is revoked.
- If the button is unavailable, check that the appropriate OAuth client and key are configured and the current build is running. If authenticated Gmail returns a restriction or quota error, check the Google account's sending restrictions and project metrics. Reconnecting does not reset Medverse quota.

## Current verification and remaining work

Verification in this checkout covered the cloud and desktop frontend builds, 224 focused backend tests across the regression and follow-up runs, four environment-dependent skips, PostgreSQL migration from an existing `0027` database, concurrency for two tenants sharing a Google account, and one durable worker submission with a simulated Gmail response. A Windows test verified loopback state handling and a dummy DPAPI round trip under the current Windows user.

The test-signed 1.0.2 installer is `backend/build/pilot-1.0.2-20261205-220529/releases/v1.0.2/Medverse_Setup.exe`. Its SHA-256 is `f1fc63115b7a9945034e0b4439e86b8e9f8b0cdbcf042d702b585c7b4e15c272`. The compiled Windows service migrated a disposable database to `0028` and shut down cleanly. SignTool and the release manifest verifier passed.

The implemented categories are invoice PDFs and payment reminders plus test email. Automatic invoice enqueue is a best-effort post-response hook. A service crash after billing commits and before the hook enqueues can leave a bill unsent. The invoice remains available for manual sending. Dedicated workflows for quotes, purchase orders, credit/debit notes, statements, receipts, reports and inventory notifications, branch-specific accounts and policies, multilingual per-category customization, and signed desktop policy distribution need further implementation. Test mail is sent interactively. Scheduling and cancellation are currently provided by reminder campaigns. An installed 1.0.2 live OAuth/send test, migration rehearsal with production-sized data, Google verification and production deployment remain pending.

## Source map

| Area | Files |
| --- | --- |
| Gmail provider, token handling and quota | `backend/app/core/gmail.py`, `backend/app/core/gmail_desktop.py` |
| Queued invoice and reminder delivery | `backend/app/core/gmail_invoices.py`, `backend/app/core/reminders.py`, `backend/app/worker.py`, `backend/app/routers/sales.py` |
| Tenant and Super Admin API | `backend/app/routers/notifications.py`, `backend/app/routers/superadmin.py` |
| Database | `backend/app/models/gmail.py`, `backend/app/models/notifications.py`, `backend/app/models/__init__.py`, `backend/alembic/versions/0028_gmail_connections.py` |
| Desktop system browser and user interfaces | `backend/app/desktop/launcher.py`, `frontend/src/pages/RemindersPage.tsx`, `frontend/src/superadmin/SaClientDetailPage.tsx`, `frontend/src/superadmin/SaGmailCard.tsx` |
| Regression coverage | `backend/tests/test_email_reminders.py`, `backend/tests/test_deploy_modes.py`, `backend/tests/golden/cloud_routes.txt`, `backend/tests/test_desktop_build.py` |
