# Baseline (S0) - Medverse Local-First

Measured 2026-11-10 in the assistant sandbox (Linux, Python 3.12.3, Node 22, PostgreSQL 16.15) from repo_5f28beb.zip. Windows was NOT used.

## Results (real output seen this session)

| Item | Command | Result |
|---|---|---|
| Backend pytest, original code (SQLite in-memory) | `cd backend; python -m pytest` | 2145 collected: 2132 passed, 12 failed, 1 skipped (28 min 55 s) |
| Backend pytest, after S0 changes | same | 2134 passed, 10 failed, 1 skipped (26 min 29 s) |
| Alembic on empty PostgreSQL 16 | `alembic upgrade head` | reached 0023 (head) in 3 s |
| Model/migration drift | `alembic check` | "No new upgrade operations detected." |
| Seed | `python -m scripts.seed` | permissions OK, 4 plans added, Super Admin created |
| Live E2E on PostgreSQL (APP_ENV=development, uvicorn alone) | `python -m scripts.e2e_live` | 7/7 passed, 31 s, tag 7490ab |
| Frontend | `npm ci`, `npm run typecheck`, `npm run build`, `npm test` | ci ok; typecheck exit 0; build exit 0 (24.6 s); test 5/5 pass |

## The 12 failures on the original code (S0 view; S0b below resolves the 10)

Fixed in S0 (2), both stale expectations, no app code touched:
- `test_models::test_all_expected_tables_registered`: expected table set lacked `expenses` (migration 0023).
- `test_deploy_files::test_procfile_runs_uvicorn_from_backend_on_platform_port`: Procfile now has a `worker:` line; test assumed one line.
Neither is listed as "known failing" in PROJECT_DOCS (no such list found), so this was a judgement call; revert if you disagree.

Still failing (10), NOT fixed. Causes are from the assertion output only, not root-caused:
1. `test_branch_scope::test_dashboard_follows_the_selected_branch_and_all`: Civil branch today_sales_count is 1, test expects 2.
2. `test_client_customers_drafts::test_ledger_lists_sales_newest_first_with_payments_and_balance`: balance 0.0, test expects 100.0 (comment predates the #19b "paid in one mode" fix; likely stale test).
3. `test_client_profit_report::test_needs_reports_profit_permission`: error text is 'Missing permission: reports.profit', test expects 'Access Denied'.
4. `test_client_refunds_payments::test_lock_order_is_clients_then_products_then_batches`: lock list now also contains BranchStock before ProductBatch (D38); likely stale, but the correct lock order should be confirmed.
5. `test_client_reset::test_reset_keeps_client_owner_payments_and_clears_the_rest`: UNIQUE constraint on storefront_configs.slug (reset code or test setup; its commit message says "written, NOT run").
6. `test_client_sales::test_list_sales_newest_first_scoped_and_shaped`: one shape check on the list response fails.
7-8. `test_core_tenancy_audit_provisioning` (2 tests): fake request (SimpleNamespace) has no `headers`; fixture likely stale.
9-10. `test_history_edit` (2 edit-purchase tests): API returns 400 "Item 1: product name is required."; payload predates that validation.

## S0b: triage of the 10 failures (assistant sandbox, 2026-11-10)

All 10 were STALE TESTS (code changed on purpose, test expectation old). No app code was changed. No REAL BUG found.

DECISION (owner, 2026-11-10): the 10 tests were DELETED instead of updated. Coverage they gave is gone until re-written (see "Coverage lost" below).

| # | Test | Class | Evidence | Fix |
|---|---|---|---|---|
| 1 | test_branch_scope::test_dashboard_follows_the_selected_branch_and_all | STALE (test typo) | `routers/dashboard.py` counts `func.count(Sale.id)` = bills. `_world` posts ONE Civil bill of qty 2. Same file's `test_staff_dashboard...` already expects count 1 for Civil | Deleted (was: Civil count 2 -> 1) |
| 2 | test_client_customers_drafts::test_ledger_lists_sales_...balance | STALE | PROJECT_DOCS #19b: paid = max(payment rows, amount_paid) (`core/billing.sale_paid`, used in `routers/customers.py:71`). Also `total_due` 250 -> 150 (surfaced after the first fix; matches the /api/customers list test, Asha = 150) | Deleted (was: balance 100 -> 0; total_due 250 -> 150) |
| 3 | test_client_profit_report::test_needs_reports_profit_permission | STALE | Route uses `require_permission("reports.profit")` -> `core/deps.py:114` "Missing permission: <code>"; PROJECT_DOCS permission table says the same | Deleted (was: expect "Missing permission: reports.profit") |
| 4 | test_client_refunds_payments::test_lock_order_... | STALE | D38 added `bs.change()` (locks BranchStock, `core/branch_stock.py:77`) inside `routers/refunds.py` between the product lock and the batch lock | Deleted (was: assert Client, Product first, then {BranchStock, ProductBatch}) |
| 5 | test_client_reset::test_reset_keeps_client_owner_payments... | STALE (test setup) | `_fill()` is called for two shops with the same hard-coded storefront slug; `storefront_configs.slug` is UNIQUE. Error is raised in `_fill`, before any reset code runs | Deleted (was: slug = f"reset-test-shop-{cid}") |
| 6 | test_client_sales::test_list_sales_newest_first_scoped_and_shaped | STALE | `core/billing._sale()` now returns `doctor_name`, `doctor_reg_no` (feature covered by `tests/test_client_customers_doctors_p1.py`; not described in PROJECT_DOCS) | Deleted (was: add both keys to SALE_KEYS) |
| 7-8 | test_core_tenancy_audit_provisioning (2 tests) | STALE | `core/audit.py:23` `_branch_tag` reads `request.headers` (D39); fake request had none. A real Starlette Request always has headers | Deleted (was: fake request gets `headers={}`) |
| 9-10 | test_history_edit (2 purchase-edit tests) | STALE | `routers/purchases.py:287` `book_bulk_lines` reads `name`; helper sent `product_name`. PROJECT_DOCS #19 already lists both as "known failing before" for this exact reason | Deleted (was: payloads use `name`) |

Result (only the 8 affected files, SQLite): **150 passed, 0 failed** (2 min 11 s). Before: 150 passed + 10 failing = 160 collected. Full suite NOT run in the sandbox (as asked); expected on the full run: 2134 passed, 0 failed, 1 skipped (2145 - 10 deleted = 2135 collected) - to be confirmed on the user's PC.

Observations (no change made):
- Lock order is inconsistent in ONE place: `refunds.py` locks BranchStock then ProductBatch; `sales.py`, `stock_transfers.py` and `sale_edit.py` lock ProductBatch then BranchStock. Both sit under the same Product row lock, so two transactions on one product cannot interleave there; still worth a real PostgreSQL concurrency test (S4c).
- `sales.py` locks products in request order, `refunds.py` in ascending id (S4c).
- PROJECT_DOCS does not mention doctor_name / doctor_reg_no on the sale dict.

Coverage lost by deleting (re-write later if wanted): branch-scoped dashboard counts for Civil/Main/all; ledger balance + total_due for one-mode-paid bills; 403 message for /api/reports/profit without permission; refund lock order; client reset keeps owner + payments and clears the rest (the whole happy path of reset-data now has no test); sales list row shape; audit row with IP and the support-mode audit label; editing a purchase bill (stock + batch correction, and the 409 when stock is already sold).


## Postgres-only code vs tests

- `with_for_update`: 35 occurrences in 18 files under backend/app (sales, refunds, payments, purchase_*, sale_edit, stock_transfers, branches, branch_stock, batches, superadmin*, storefront_*, website_*, reminders).
- `skip_locked`: core/website_build.py and core/reminders.py.
- `to_char` / `date_trunc`: routers/reports.py and core/profit_report.py (SQLite takes a `strftime` branch).
- No pytest test runs on PostgreSQL: tests/conftest.py forces `sqlite:///:memory:`. Row locks are no-ops there, and the to_char/date_trunc branches are executed by no test.
- Only 2 tests mention locks (both spy on lock order): test_client_sales and test_client_refunds_payments (the failing one above).
- Real PostgreSQL was exercised only by migrations, `alembic check`, seed and e2e_live (portal flows), not by the billing/report paths above.

## NOT RUN

Anything on Windows (run_offline.ps1, service, installer); two-PC LAN; browser E2E; PostgreSQL concurrency; pytest on PostgreSQL; root-causing the 10 remaining failures.

## Secrets

PROJECT_DOCS records that a real `.env` was once committed to the old Flask repo. Rotate every secret that was ever committed. No secret was printed or stored this session; the sandbox used throwaway values.
