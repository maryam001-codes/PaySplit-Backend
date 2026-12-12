# PaySplit Backend — Architecture

This describes the system **as built**. For the schema see [database.md](database.md). For provider details see [providers.md](providers.md).

## 1. Principles

1. **Provider-agnostic core.** The split engine, ledger and scheduler never import a vendor. Payment, KYC and email sit behind small port interfaces (`app/ports/`). Adapters are picked by configuration: `PAYMENT_PROVIDER`, `EMAIL_PROVIDER`, and the KYC region router.
2. **Ledger-first money.** Amounts are integer kobo (`BIGINT`). Balances are derived from immutable double-entry `ledger_entries`; there are no mutable balance columns.
3. **The database enforces correctness.** Unique and partial unique indexes, check constraints, `SELECT … FOR UPDATE` row locks, a PostgreSQL advisory lock for the scheduler, and a trigger that blocks ledger edits.
4. **Strict backend gating.** Email verification, KYC approval, ownership and tier limits are checked server-side on every protected route, through FastAPI dependencies and service checks.
5. **Thin routers, fat services.** Routers validate input, authorize and map errors to HTTP. Services hold all business logic and are unit-testable without HTTP.

## 2. Layers and modules

```text
app/
├── main.py              FastAPI app, lifespan (starts scheduler loop), router registration
├── core/
│   ├── config.py        Pydantic settings, production validation (is_production, validate_required_settings)
│   ├── security.py      scrypt password hashing, JWT issue/verify, token hashing, masking
│   ├── dependencies.py  get_current_user → get_verified_user → get_kyc_approved_user
│   ├── rate_limit.py    in-memory sliding-window limiter, client_ip_from_request (last X-Forwarded-For)
│   └── logging.py       JSON logs with sensitive-key redaction
├── db/session.py        engine/session factory, normalize_database_url (psycopg 3, sslmode)
├── models/              users, auth tokens, KYC, destinations, ledger, split, transfers, notifications
├── schemas/             Pydantic request/response models
├── ports/               PaymentProvider, VerificationProvider, EmailProvider + normalized types
├── adapters/
│   ├── payments/        paystack.py (live), hepaid.py (alternative), factory
│   ├── verification/    dojah.py, router.py (country → provider)
│   └── email/           smtp.py (live, ZeptoMail), resend.py, factory
├── services/
│   ├── auth_service.py          register, verify, login, refresh rotation, reset
│   ├── kyc_service.py           start KYC, apply webhook result, tier upgrade
│   ├── account_service.py       collection-account provisioning (BVN/NIN must match KYC hash)
│   ├── wallet_service.py        wallets + move-to-salary
│   ├── beneficiary_service.py   beneficiaries (bank name resolved with provider)
│   ├── rule_service.py          rule CRUD + validation + preview
│   ├── split_math.py            pure allocation math (no DB)
│   ├── split_engine.py          execution orchestration (locks, items, ledger, transfers)
│   ├── ledger_service.py        balanced postings, derived balances
│   ├── payin_service.py         webhook → incoming credit → ledger → split
│   ├── transfer_service.py      payouts, webhook status, reconcile, safe retry
│   ├── statement_service.py     history, receipts, CSV, dashboard
│   ├── notification_service.py  in-app notifications
│   ├── data_export_service.py   personal data export (masked)
│   └── audit_service.py         audit log writer
├── api/health.py        GET / and GET /health
├── api/v1/              one router per area (see README §11)
└── workers/
    ├── scheduler.py     one pass: split unsplit credits, reconcile stale transfers
    └── runner.py        advisory-locked run_scheduler_once + background loop
```

## 3. Ports

| Port | Methods (simplified) | Normalized output |
|---|---|---|
| `PaymentProvider` | `create_virtual_account(user, identity_type, identity_number)`, `resolve_bank_account`, `initiate_transfer(amount_kobo, recipient, idempotency_key, narration)`, `get_transfer_status`, `verify_webhook(headers, raw_body)`, `parse_webhook` | Payment events `PAYIN_CONFIRMED`, `TRANSFER_SUCCESS`, `TRANSFER_FAILED`; transfer status `pending/retrying/success/failed` |
| `VerificationProvider` | `start_kyc`, `get_status`, `verify_webhook`, `parse_webhook` | KYC status `not_started`, `in_progress`, `pending_review`, `action_required`, `approved`, `rejected` |
| `EmailProvider` | `send_email(to, subject, html, text)` | sent / failed (never raises into money flows) |

**Paystack webhook mapping:** `charge.success` → `PAYIN_CONFIRMED`; `transfer.success` → `TRANSFER_SUCCESS`; `transfer.failed` and `transfer.reversed` → `TRANSFER_FAILED`. Any other event is acknowledged as `ignored_event_type`.

## 4. Flows

### A. Onboarding, KYC and collection account
1. `POST /auth/register` hashes the password (scrypt), stores a hashed verify token (24 h), and emails it.
2. `POST /auth/verify-email` sets `email_verified_at`. Wallets, beneficiaries and draft rules are now unlocked.
3. `PATCH /profile` (country `NG`, phone), then `POST /kyc/start` with a BVN or NIN. `RegionKycRouter` routes it to Dojah. Only the masked and hashed ID is stored.
4. `POST /webhooks/kyc/dojah` verifies `x-dojah-signature` and applies the status monotonically. Approval sets `kyc_tier = 1`, writes an audit entry, creates a notification and sends an email.
5. `POST /salary-account/provision` (KYC tier ≥ 1) calls `PaymentProvider.create_virtual_account`. Providers that need an identity receive the KYC-verified BVN/NIN, which is checked against the stored hash and never stored. A ledger `user_salary_collection` account is created.

### B. Salary pay-in and automatic split
1. The provider calls `POST /webhooks/payments/{provider}`. The `{provider}` must equal `PAYMENT_PROVIDER` (otherwise 400), and the signature is checked over the raw body (otherwise 401).
2. The event is stored in `webhook_events` (unique `(provider, event_id)`). A duplicate returns 200 `already_processed`.
3. A `PAYIN_CONFIRMED` event inserts an `incoming_credit` (unique `(provider, provider_tx_ref)`; a duplicate returns `already_credited`). It posts `salary_payin`: debit pay-in clearing, credit collection.
4. If `amount ≥ MIN_SPLIT_AMOUNT_KOBO`, `SplitEngine.execute_for_credit` runs:
   - It locks the credit row and the collection ledger account (`FOR UPDATE`).
   - It inserts the `split_execution`. The partial unique index on `incoming_credit_id` makes a second one impossible.
   - Available funds are `min(credit amount, collection balance)`.
   - Active rules are ordered `priority ASC, created_at ASC, id ASC`. `split_math` computes each request: fixed is `amount_kobo`, and a percentage is `source × bps // 10000` (floor).
   - **Request > remaining:** the item is `skipped_insufficient_funds`, with requested and available amounts recorded.
   - **Wallet destination:** `wallet_allocation` posts instantly and the item is `success`.
   - **Beneficiary destination:** the per-transfer and daily tier limits are checked (`skipped_limit_exceeded` if over). Then `payout_reserve` posts, a `transfers` row is created with a deterministic idempotency key, and `initiate_transfer` is called. An immediate provider result is applied at once; otherwise the transfer stays `pending`.
   - The remainder stays in collection. The execution becomes `successful`, `partially_completed` or `failed`.
5. A `split.executed` notification and a summary email go out.

### C. Transfer outcome, reconciliation and retry
1. A transfer webhook (or an immediate result, or reconciliation) goes to `TransferService`, which locks the transfer row.
2. A final status (`success`, `failed`) is never changed. Late or out-of-order events are ignored.
3. **Success:** `payout_settle` posts (debit payout clearing, credit external settled), the item is updated, and a receipt email is sent.
4. **Failure or reversal:** `payout_reversal` posts (debit payout clearing, credit collection), returning the money. The item is marked failed, and a `transfer.failed` notification and email go out.
5. `POST /transfers/{id}/retry` first calls `get_transfer_status`. It re-sends only if the provider confirms failure, using a new attempt key. If the first attempt actually succeeded, it is settled instead, so nobody is paid twice.

### D. Manual run and scheduler
- **`POST /splits/run-now`** (KYC, 5 per minute): locks the collection account and splits the **current collection balance** with `trigger_type = manual`.
- **Scheduler** (`workers/`): `run_scheduler_once` takes a PostgreSQL advisory lock (`SCHEDULER_LOCK_ID` in `runner.py`, `pg_try_advisory_lock`) (and skips if another pass holds it). It then:
  1. splits confirmed credits with no execution;
  2. reconciles `pending`/`retrying` transfers older than 5 minutes.

  It is triggered by the in-process loop (`SCHEDULER_INTERVAL_SECONDS`) or by `POST /internal/scheduler/run` with `X-Scheduler-Token`.

### E. Wallet back to salary
`POST /wallets/{id}/move-to-salary` (KYC) locks the wallet's ledger account, checks its balance, and posts `wallet_to_salary`.

## 5. Cross-cutting concerns

| Concern | Implementation |
|---|---|
| Authorization | Dependencies per route; every lookup filtered by `user_id` (another user's id returns 404) |
| Rate limiting | `app/core/rate_limit.py`, per IP + route; limits in README §10 |
| Audit | `audit_service.record(actor, action, resource, ip, details)` on all sensitive actions |
| Logging | JSON lines; keys such as password, token, secret, authorization, api_key, provider secrets, bvn, nin and id_number are redacted |
| Errors | Domain errors raised by services → mapped to 400/403/404/409/502 by routers |
| Startup | `validate_required_settings()` fails fast in production; Alembic migrations run before uvicorn on Render |

## 6. Deployment topology

```
Internet ──HTTPS──► Render proxy (adds X-Forwarded-For) ──► uvicorn (1 instance, free plan, Frankfurt)
                                                               │  in-process scheduler loop (300 s)
                                                               ▼
                                                   Render PostgreSQL (free, Frankfurt, TLS)
External: Paystack (test) · Dojah (sandbox) · ZeptoMail SMTP · optional cron → /internal/scheduler/run
```

Single-instance assumptions: rate-limit counters are in memory. The scheduler is already safe across instances because of the advisory lock.
