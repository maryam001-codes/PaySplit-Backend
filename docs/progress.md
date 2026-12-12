# PaySplit Backend — Progress

**Last updated:** 2026-12-12 (deploy fix)
**Current branch:** `feat/data-export-and-docs`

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

- **Root URL fix (`fix/api-root-route`):** merged into `main` (`614c2d5`). `/` now returns service links instead of a 404.
- **Data export and docs (`feat/data-export-and-docs`):**
  - Added `GET /api/v1/profile/export`: a JSON download with identifiers masked, audit-logged and rate-limited.
  - The Postman collection is now generated from OpenAPI (54 requests, live base URL). Tests catch drift between the docs and the app.
  - README rewritten with the live URL, a requirement map and honest provider status. Providers, decisions, writeup, demo script, `render.yaml` and `.env.example` now say Paystack and ZeptoMail SMTP.
  - README expanded into a full reference: flows, worked split example, ledger postings, rule semantics, KYC tiers, auth, webhooks, scheduler, security and rate limits, the full endpoint table, env vars, local setup, deploy, troubleshooting and limitations. `architecture.md`, `database.md` and `testing.md` now describe the system as built, and stale HePaid-first notes in `manual-setup.md` are fixed.

## Live status (checked 2026-12-12, https://paysplit-backend-viej.onrender.com)
- `/`, `/health` (database ok, production), `/docs` and `/openapi.json` return 200. The deploy log shows migrations and startup succeeded.
- Live checks passed: register, duplicate and invalid sign-ups, login, wrong password, `/auth/me`, refresh, forgot-password.
- Guards refuse correctly: no token or a fake token gets 401; an unverified user gets 403 on money endpoints; sandbox simulation gets 403 in production; unsigned webhooks get 401; the scheduler trigger is hidden.
- Render uses Paystack, and its key matches the working test key: a signed test webhook returned 200.
- ZeptoMail SMTP: login and a real test send verified locally. Set the same variables on Render.

## Remaining / User Actions
- **Blocker:** ask Paystack (dashboard support chat) to enable Dedicated Virtual Accounts / Dedicated NUBAN in test mode. Until then, provisioning a salary account returns 502, so the pay-in to split flow cannot be shown live.
- Set the Paystack Test Webhook URL to `https://paysplit-backend-viej.onrender.com/api/v1/webhooks/payments/paystack`.
- Optional: free cron calling `POST /api/v1/internal/scheduler/run` with `X-Scheduler-Token`.
- Not done: monthly summary email, upcoming-split reminder, PDF statements (CSV exists), Sentry.
- Record the 3–5 minute demo (`docs/demo-script.md`).
