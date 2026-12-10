# PaySplit Backend — Architecture

## 1. Architectural Principles

1. **Provider-Agnostic Core:** The split engine, double-entry ledger, and scheduler never import or reference a specific payment, KYC, or email vendor. All third-party integrations sit behind small adapter interfaces (`ports`).
2. **Ledger-First Money Handling:** All amounts are integer minor units (`kobo`, `BIGINT`). Balances are never stored as mutable counters; they are derived from immutable double-entry `ledger_entries`.
3. **Database-Enforced Idempotency:** Duplicate webhooks, concurrent `Run Now` calls, and transfer retries are prevented using unique constraints and `SELECT ... FOR UPDATE` row locking in PostgreSQL.
4. **Strict Backend Gating:** KYC approval, ownership, and tier limits are enforced in service/dependency layers on every protected endpoint.

---

## 2. Proposed Directory Structure

```text
app/
├── main.py                  # FastAPI app, middleware, exception handlers, router registration
├── core/
│   ├── config.py            # Pydantic BaseSettings (.env loading, feature flags)
│   ├── security.py          # Password hashing (argon2/bcrypt), JWT issue/verify, masking helpers
│   ├── rate_limit.py        # Rate limiting setup for auth & sensitive routes
│   ├── logging.py           # Structured JSON logging with PII/secret redaction
│   └── dependencies.py      # AuthN, verified-email, KYC-approved FastAPI dependencies
├── db/
│   ├── session.py           # SQLAlchemy engine & session factory
│   └── base.py              # Declarative Base & model imports for Alembic
├── models/                  # SQLAlchemy ORM models (see docs/database.md)
├── schemas/                 # Pydantic v2 request/response DTOs
├── ports/                   # Abstract interfaces (Protocol / ABC)
│   ├── payment.py           # PaymentProvider port + normalized models
│   ├── verification.py      # VerificationProvider port + normalized models
│   └── email.py             # EmailProvider port
├── adapters/                # Concrete third-party implementations
│   ├── payments/
│   │   ├── hepaid.py        # Primary payment adapter
│   │   └── paystack.py      # Fallback payment adapter (if needed)
│   ├── verification/
│   │   ├── dojah.py         # Nigeria KYC (BVN/NIN + liveness) adapter
│   │   └── router.py        # Region router selecting VerificationProvider by country
│   └── email/
│       └── resend.py        # Resend transactional email adapter
├── services/                # Business logic (vendor-independent)
│   ├── auth_service.py
│   ├── kyc_service.py
│   ├── account_service.py   # Virtual collection account provisioning & balances
│   ├── wallet_service.py    # Wallets CRUD & wallet-to-salary internal ledger moves
│   ├── beneficiary_service.py
│   ├── rule_service.py      # Split rule CRUD, validation, priority ordering
│   ├── ledger_service.py    # Double-entry posting & derived balance queries
│   ├── split_engine.py      # Pure allocation math + execution orchestration
│   ├── transfer_service.py  # Idempotent beneficiary payouts & reconciliation
│   ├── statement_service.py # Transaction history, JSON receipts, CSV statements
│   └── audit_service.py     # Audit log writer
├── api/
│   ├── health.py            # GET /health (DB connectivity check)
│   └── v1/
│       ├── auth.py          # /api/v1/auth/*
│       ├── profile.py       # /api/v1/profile, /api/v1/kyc/*
│       ├── accounts.py      # /api/v1/salary-account, expected salary date
│       ├── wallets.py       # /api/v1/wallets/*
│       ├── beneficiaries.py # /api/v1/beneficiaries/*
│       ├── rules.py         # /api/v1/split-rules/*, /preview
│       ├── splits.py        # /api/v1/splits/*, /run-now
│       ├── transactions.py  # /api/v1/transactions/*, /receipt, /statement.csv
│       ├── dashboard.py     # /api/v1/dashboard
│       ├── webhooks.py      # /api/v1/webhooks/payments/{provider}, /kyc/{provider}
│       └── sandbox.py       # /api/v1/sandbox/simulate-payin (env-flag gated)
└── workers/
    └── scheduler.py         # Background safety-net job (unprocessed credits & transfer reconciliation)
```

---

## 3. Port Interfaces (Provider-Agnostic Boundaries)

### `VerificationProvider`
- `start_kyc(user_id, country, id_type, id_number_masked_or_raw, metadata) -> KycSessionResult`
- `get_status(provider_reference) -> NormalizedKycStatus`
- `verify_webhook(headers, raw_body) -> bool`
- `parse_webhook(payload) -> NormalizedKycEvent`
- Normalized statuses: `not_started`, `in_progress`, `pending_review`, `action_required`, `approved`, `rejected`.
- `RegionKycRouter`: maps `country == "NG"` to `DojahAdapter`; unsupported countries raise a clear `UnsupportedRegionError`.

### `PaymentProvider`
- `create_virtual_account(user_id, full_name, email, bvn_or_nin_ref) -> VirtualAccountResult`
- `simulate_pay_in(account_number, amount_kobo, reference) -> PayInSimulationResult` *(sandbox only)*
- `resolve_bank_account(bank_code, account_number) -> BankAccountLookupResult`
- `initiate_transfer(amount_kobo, recipient_details, idempotency_key, narration) -> TransferResult`
- `get_transfer_status(provider_reference) -> NormalizedTransferStatus`
- `verify_webhook(headers, raw_body) -> bool`
- `parse_webhook(payload) -> NormalizedPaymentEvent`
- Normalized transfer statuses: `pending`, `success`, `failed`, `retrying`.

### `EmailProvider`
- `send_email(to, subject, html_body, text_body, idempotency_key=None) -> EmailResult`

---

## 4. Core End-to-End Flows

### Flow A: Onboarding, KYC & Collection Account
1. User registers (`POST /auth/register`) -> password hashed, verification token created, Resend sends verification email.
2. User verifies email (`POST /auth/verify-email`) -> `email_verified_at` set; dashboard & draft configuration unlocked.
3. User sets country (`NG`) and phone (`PATCH /profile`), then initiates KYC (`POST /kyc/start`) choosing `BVN` or `NIN` + liveness via `RegionKycRouter -> DojahAdapter`.
4. Dojah webhook (`POST /webhooks/kyc/dojah`) verifies `x-dojah-signature`, updates `kyc_verifications.status` monotonically, logs audit entry, and sends KYC result email.
5. Once KYC is `approved`, user (or post-approval hook) provisions their dedicated virtual collection account (`POST /salary-account/provision`) via `PaymentProvider`.

### Flow B: Incoming Salary Pay-In & Automatic Split
1. Payment provider sends pay-in webhook (`POST /webhooks/payments/{provider}`).
2. Verify signature (`verify_webhook`). Store raw event in `webhook_events` keyed by `(provider, event_id)`—if duplicate, return `200 OK` immediately.
3. For a confirmed pay-in event:
   - Insert `incoming_credits` row with `UNIQUE(provider, provider_tx_ref)`. If already exists, return `200 OK` (no duplicate credit).
   - Post balanced double-entry ledger entries: `DEBIT provider_settlement_clearing` / `CREDIT user_salary_collection` for `amount_kobo`.
   - Check `amount_kobo >= min_split_amount_kobo` (configurable). If eligible, trigger `split_engine.execute_for_credit(credit_id)`.
4. `split_engine.execute_for_credit(credit_id)`:
   - Acquires row lock (`SELECT ... FOR UPDATE`) on `incoming_credits` and `ledger_accounts` (user's salary collection account).
   - Inserts `split_executions` row with `UNIQUE(incoming_credit_id)`—guarantees **at most one** automatic split per credit.
   - Loads active `split_rules` ordered by `priority ASC, created_at ASC, id ASC`.
   - Computes requested amount per rule:
     - `fixed`: `rule.amount_kobo`
     - `percentage`: `(credit.amount_kobo * rule.percentage_bps) // 10000` (floor to integer kobo)
   - Evaluates against `remaining_available_kobo`:
     - If `requested > remaining_available_kobo`: record `split_execution_items` as `skipped_insufficient_funds` with `requested_amount_kobo` and `available_amount_kobo`, continue to next rule.
     - If `wallet` destination: post instant double-entry (`DEBIT user_salary_collection` / `CREDIT user_wallet`), decrement `remaining_available_kobo`, mark item `success`.
     - If `beneficiary` destination: check KYC tier per-transfer & daily caps; reserve funds in ledger (`DEBIT user_salary_collection` / `CREDIT pending_payout_clearing`), create `transfers` row with deterministic `idempotency_key`, decrement `remaining_available_kobo`, mark item `pending`, and dispatch `PaymentProvider.initiate_transfer(...)`.
   - Remainder stays in `user_salary_collection`.
   - Send split summary email via `EmailProvider`.

### Flow C: Transfer Webhooks, Reconciliation & Retries
1. Outbound transfer webhook arrives -> verify signature -> deduplicate in `webhook_events`.
2. Lock `transfers` row:
   - Never move a finalized status (`success` or `failed_reversed`) backwards.
   - On `success`: post `DEBIT pending_payout_clearing` / `CREDIT external_payout_settled`; update `split_execution_items` and parent `split_executions` status; send disbursement receipt email.
   - On `failed`: post reversing ledger entry `DEBIT pending_payout_clearing` / `CREDIT user_salary_collection` so funds return to the user's collection account; update item/execution status; send failed-transfer alert email.
3. Before any manual or scheduled retry of a `pending`/`uncertain` transfer, call `PaymentProvider.get_transfer_status(provider_reference)` to reconcile truth first.

### Flow D: Manual `Run Now` & Safety-Net Scheduler
- **Manual `Run Now` (`POST /splits/run-now`):** Locks the user's `user_salary_collection` account, computes `available_unallocated_kobo` (collection balance minus any pending/reserved amounts), and runs the same `split_engine` logic with `trigger_type = "manual"`.
- **Scheduler (`workers/scheduler.py`):** Runs periodically (e.g., via APScheduler or CLI/cron) to:
  1. Find `incoming_credits` with `status = 'confirmed'` and no `split_executions` row (missed webhook/crash recovery) and run `split_engine`.
  2. Reconcile `transfers` stuck in `pending` beyond a threshold via `PaymentProvider.get_transfer_status()`.
