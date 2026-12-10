# PaySplit Backend — Implementation Roadmap & Commit Sequence

**Workflow rule:** Every task is implemented on its own dedicated branch created from the latest working state, **never on `main`**. Commit locally on that branch only; do not merge or push. Before each commit, verify `git status` and `git diff --staged` contain no `.env`, secrets, or `docs/source/` files.

---

## Day 1 — Foundation, Provider Smoke Test, Schema & Auth

### Task 1: Project Setup & Config Baseline
- **Branch:** `chore/project-setup`
- **Scope:** Initialize Python/FastAPI project skeleton (`app/`, `tests/`), `pyproject.toml`/`requirements.txt`, `.env.example`, `.gitignore` (ensuring `.env` and `docs/source/` are ignored), Pydantic `BaseSettings` (including `HEPAID_SECRET_KEY`), structured logging with PII redaction, and `GET /health`.
- **Acceptance criteria:** App boots cleanly, `GET /health` returns `200`, `pytest` runs with a sample test, and `.env.example` has placeholders only.
- **Commit:** `chore: initialize FastAPI project structure, settings, and health check`

### Task 2: Payment Provider Port & HePaid Smoke Test (with Paystack Fallback Gate)
- **Branch:** `feat/payment-provider-smoke-test`
- **Scope:** Define `PaymentProvider` port (`app/ports/payment.py`) and normalized models. Implement `HePaidAdapter` (`app/adapters/payments/hepaid.py`) and run a real sandbox smoke test: create virtual account, simulate pay-in, initiate transfer, and verify webhook signature. If HePaid is unreachable/unsupported after a short time-box, verify Paystack official docs in `docs/providers.md` and implement `PaystackAdapter`.
- **Acceptance criteria:** Real sandbox smoke test passes all 4 operations behind `PaymentProvider` without touching core business logic.
- **Commit:** `feat: add PaymentProvider port and verified payment sandbox adapter`

### Task 3: Database Schema, Alembic Migrations & Ledger Core
- **Branch:** `feat/database-and-ledger`
- **Scope:** SQLAlchemy 2.0 models for all tables in `docs/database.md`, initial Alembic migration, `kyc_tier_limits` seed, and `ledger_service.py` (atomic double-entry posting, balance derivation, zero-sum assertion).
- **Acceptance criteria:** `alembic upgrade head` succeeds on PostgreSQL; unit tests verify balanced postings, `amount_kobo > 0`, and derived balances.
- **Commit:** `feat: add PostgreSQL schema, Alembic migrations, and double-entry ledger service`

### Task 4: Authentication, Email Verification & Audit Logging
- **Branch:** `feat/auth-and-email`
- **Scope:** `EmailProvider` port + `ResendAdapter`, `audit_service.py`, auth endpoints (`/auth/register`, `/auth/verify-email`, `/auth/resend-verification`, `/auth/login`, `/auth/refresh`, `/auth/forgot-password`, `/auth/reset-password`), JWT dependencies, and rate limiting on auth routes.
- **Acceptance criteria:** Full auth + email verification flow works; unverified users cannot proceed to profile/KYC; rate limits and audit logs verified by integration tests.
- **Commit:** `feat: implement auth, email verification via Resend, rate limiting, and audit logs`

---

## Day 2 — KYC, Destinations, Split Engine & Transfers

### Task 5: Regional KYC (Dojah) & Virtual Collection Account Provisioning
- **Branch:** `feat/kyc-and-virtual-account`
- **Scope:** `VerificationProvider` port, `RegionKycRouter`, `DojahAdapter` (BVN or NIN + liveness), `/profile`, `/kyc/start`, `/kyc/status`, `/webhooks/kyc/dojah` (HMAC-SHA256 `x-dojah-signature`), strict KYC-approved dependency gate, PII masking, and `/salary-account/provision` + expected salary date endpoints.
- **Acceptance criteria:** Draft-only access before KYC `approved`; virtual account provisioned post-KYC; Dojah webhook signature and monotonic status updates tested.
- **Commit:** `feat: integrate Dojah KYC with region router and virtual salary account provisioning`

### Task 6: Wallets, Beneficiaries & Split Rules CRUD + Preview
- **Branch:** `feat/wallets-beneficiaries-rules`
- **Scope:** Wallets CRUD (optional target, progress calculation, delete guard if non-zero/pending, wallet-to-salary internal ledger move), Beneficiaries CRUD (bank account lookup via `PaymentProvider`, masked account numbers), Split Rules CRUD (one rule per destination, `amount > 0`, `percentage_bps in (1, 10000]`, active percentage sum `<= 10000`, priority `1..10`, `draft`/`active`/`paused`), and `POST /split-rules/preview`.
- **Acceptance criteria:** All validation and ownership rules enforced; integration tests cover duplicate-destination rejection and >100% percentage rejection.
- **Commit:** `feat: add wallets, beneficiaries, split rules CRUD, and preview endpoint`

### Task 7: Split Execution Engine, Pay-In Webhook & Manual `Run Now`
- **Branch:** `feat/split-engine-and-payin`
- **Scope:** `split_engine.py` (row locking, floor rounding, `priority ASC, created_at ASC, id ASC`, insufficient-funds skip with requested/available recording, remainder in collection account), `POST /webhooks/payments/{provider}` (signature check, `webhook_events` + `incoming_credits` idempotency, configurable minimum credit threshold), `POST /splits/run-now`, and env-gated `POST /sandbox/simulate-payin`.
- **Acceptance criteria:** Unit + integration tests prove zero double-splits under duplicate webhooks or concurrent `Run Now`, exact kobo floor math, and accurate execution breakdowns.
- **Commit:** `feat: implement deterministic split engine, pay-in webhook, and manual run-now`

### Task 8: Outbound Transfers, Transfer Webhooks, Reconciliation & Safety-Net Scheduler
- **Branch:** `feat/transfers-and-reconciliation`
- **Scope:** `transfer_service.py` (KYC tier per-transfer & daily caps, ledger reserve/settle/reverse, deterministic `idempotency_key`), transfer webhook handling (monotonic status, reversal on failure, email receipts/alerts), `get_transfer_status()` reconciliation before retry, and `workers/scheduler.py` safety net for missed credits and stale pending transfers.
- **Acceptance criteria:** Failed transfers reverse funds cleanly; out-of-order webhooks never regress finalized status; pending transfers reconcile before retry.
- **Commit:** `feat: add idempotent transfers, webhook reconciliation, and safety-net scheduler`

---

## Day 3 — Read APIs, Hardening, Deployment & Deliverables

### Task 9: Dashboard, Transaction History, JSON Receipts & CSV Statements
- **Branch:** `feat/dashboard-receipts-statements`
- **Scope:** `GET /dashboard` (collection balance, wallet balances, salary received, allocated, remaining, next expected date, recent activity), `GET /transactions` (paginated, filterable, searchable), `GET /splits` & `GET /splits/{id}`, `GET /transactions/{id}/receipt` (JSON), and `GET /statements/export.csv`.
- **Acceptance criteria:** Dashboard and CSV statement totals reconcile 100% with `ledger_entries`.
- **Commit:** `feat: add dashboard summary, transaction history, JSON receipts, and CSV statements`

### Task 10: Security Hardening, Full Test Suite, OpenAPI/Postman & Render Deployment
- **Branch:** `chore/deploy-and-docs`
- **Scope:** Final security review (IDOR, masking, rate limits, secret hygiene), export OpenAPI spec + Postman/curl collection, write `README.md` + tool-choice writeup (including internal wallet ledger rationale), deploy FastAPI + PostgreSQL to Render free tier, and run live E2E smoke test.
- **Acceptance criteria:** Full `pytest -q --tb=short` passes; live Render URL `/health` and `/docs` respond; all assessment deliverables complete.
- **Commit:** `docs: add README, tool-choice writeup, API collection, and deployment config`

### Optional Last Task (Only If Time Permits): PDF Statements
- **Branch:** `feat/pdf-statements`
- **Scope:** Add `GET /statements/export.pdf` using a lightweight Python PDF library (justify dependency before adding).
- **Commit:** `feat: add optional PDF account statement export`
