# PaySplit Backend — Progress

**Last updated:** 2026-12-12 (deploy fix)
**Current branch:** `main`

## Completed
- **Planning phase (`docs/project-planning`):** Merged into `main` (`51d6568`).
- **Task 1 (`chore/project-set-up`):** Merged into `main` (`f35cdbc`).
- **Task 2 (`feat/payment-provider-smoke-test`):** Merged into `main` (`2f00003`).
- **Task 3 (`feat/database-and-ledger`):** Merged into `main` (`4cab918`).
- **Task 4 (`feat/auth-and-email`):** Merged into `main` (`d99067a`).
- **Task 5 (`feat/kyc-and-virtual-account`):** Merged into `main` (`dfa4071`).
- **Task 6 (`feat/wallets-beneficiaries-rules`):** Merged into `main` (`e0897d7`).
- **Task 7 (`feat/split-engine-and-payin`):** Merged into `main` (`451e281`).
- **Task 8 (`feat/transfers-and-reconciliation`):** Merged into `main` (`0233655`).
- **Task 9 (`feat/dashboard-receipts-statements`):** Merged into `main` (`955b33c`).
- **Task 10 (`chore/deploy-and-docs`):**
  - Added database connectivity probe to `GET /health` (`app/api/health.py`, `tests/test_health.py`).
  - Added Render Blueprint (`render.yaml`) for FastAPI + PostgreSQL free tier.
  - Added `scripts/export_openapi.py`, exported `docs/openapi.json`, added `docs/postman_collection.json`, and `tests/test_openapi_export.py`.
  - Added `docs/tool_choice_writeup.md` and updated `README.md` with setup, architecture, curl examples, and Render deployment instructions.

- **Deploy fix and gap closing (on `main`, one commit):**
  - Fixed both Render migration crashes: the `created_at` seed and duplicate table creation. Each migration now creates only its own tables.
  - Fixed split crash on PostgreSQL (shared `destination_type` enum).
  - Added PostgreSQL TLS handling and a `.python-version` pin (3.12.10).
  - Startup fails with clear errors when `DATABASE_URL` or `JWT_SECRET_KEY` is missing.
  - Added in-app notifications (migration 0002).
  - Ledger rows are now immutable (ORM guard and trigger, migration 0003).
  - The pay-cycle scheduler runs in-process and through a token trigger.
  - Added an SMTP email provider.
  - Rate limiting now ignores spoofed IPs, and money endpoints are rate-limited.
  - HePaid virtual accounts are created with the verified BVN/NIN.
  - Verified: 69 tests on SQLite and on real PostgreSQL 19; `alembic upgrade head`, downgrade and re-upgrade on PostgreSQL; local uvicorn `/health`, `/docs` and `/openapi.json` return 200; HePaid sandbox virtual-account creation returns PASS.

## Remaining / User Actions
- Push `main`; Render redeploys. Then check the Render log shows `Running upgrade ... 0003_ledger_immutability` and `/health` returns 200.
- Set the Render env vars (see README). Register the HePaid webhook, then set `HEPAID_WEBHOOK_SECRET`.
- Optional: point a free cron service at `POST /api/v1/internal/scheduler/run` with `X-Scheduler-Token`.
- Unconfirmed with HePaid: test deposit into a virtual account, funding the test balance, and test transfer settlement (one test transfer returned 422).
- Not done: user data export, monthly summary email, upcoming-split reminder, PDF statements (CSV exists), Sentry, notifications in the Postman collection.
- Record the 3–5 minute demo (docs/demo-script.md).
