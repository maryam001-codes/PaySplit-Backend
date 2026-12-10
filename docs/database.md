# PaySplit Backend — Database & Double-Entry Ledger Design

**Database:** PostgreSQL 15+  
**Money rule:** All monetary amounts are stored as `BIGINT` in minor units (`kobo`, `1 NGN = 100 kobo`). No `FLOAT` or `NUMERIC` money columns. Currency (`NGN`) is always explicit.

---

## 1. Double-Entry Ledger Model

### `ledger_accounts`
Represents every internal and system-clearing account.
- `id` (UUID PK)
- `user_id` (UUID FK -> `users.id`, nullable for system clearing accounts)
- `account_type` (ENUM: `user_salary_collection`, `user_wallet`, `system_payin_clearing`, `system_payout_clearing`, `system_external_settled`)
- `wallet_id` (UUID FK -> `wallets.id`, nullable, unique when set)
- `currency` (VARCHAR(3), default `'NGN'`, NOT NULL)
- `created_at` (TIMESTAMPTZ, NOT NULL)
- **Constraint:** `UNIQUE(user_id, account_type)` where `account_type = 'user_salary_collection'` (partial unique index).

### `ledger_transactions`
Groups balanced `ledger_entries` into an atomic financial event.
- `id` (UUID PK)
- `reference` (VARCHAR(64), UNIQUE, NOT NULL)
- `tx_type` (ENUM: `salary_payin`, `wallet_allocation`, `wallet_to_salary`, `payout_reserve`, `payout_settle`, `payout_reversal`)
- `idempotency_key` (VARCHAR(128), UNIQUE, NOT NULL)
- `description` (TEXT)
- `metadata_json` (JSONB)
- `created_at` (TIMESTAMPTZ, NOT NULL)

### `ledger_entries` (Immutable, Append-Only)
- `id` (UUID PK)
- `ledger_transaction_id` (UUID FK -> `ledger_transactions.id`, NOT NULL)
- `ledger_account_id` (UUID FK -> `ledger_accounts.id`, NOT NULL)
- `direction` (ENUM: `debit`, `credit`, NOT NULL)
- `amount_kobo` (BIGINT, NOT NULL, `CHECK (amount_kobo > 0)`)
- `currency` (VARCHAR(3), NOT NULL)
- `created_at` (TIMESTAMPTZ, NOT NULL)
- **Indexes:** `(ledger_account_id, created_at DESC)`, `(ledger_transaction_id)`.

### Balance Derivation & Invariants
- **Account balance:** `SUM(CASE WHEN direction = 'credit' THEN amount_kobo ELSE -amount_kobo END)` for `user_salary_collection` and `user_wallet` (liability/credit-normal accounts).
- **Zero-sum invariant:** For every `ledger_transaction_id`, `SUM(debits) == SUM(credits)` (enforced in `ledger_service` inside the DB transaction and verified by tests).
- **Immutability:** `ledger_entries` are never updated or deleted; reversals/refunds create a new `ledger_transaction` with opposite `direction` entries.

---

## 2. Core Domain Tables

### `users` & `email_verification_tokens` / `password_reset_tokens`
- `users`: `id` (UUID PK), `first_name`, `last_name`, `email` (CITEXT/lowercase UNIQUE), `password_hash`, `country` (VARCHAR(2)), `phone_number`, `email_verified_at` (TIMESTAMPTZ nullable), `expected_salary_day` (SMALLINT nullable, `CHECK (expected_salary_day BETWEEN 1 AND 31)`), `kyc_tier` (SMALLINT, default `0`), `is_active` (BOOLEAN, default `true`), `created_at`, `updated_at`.
- `auth_tokens`: `id` (UUID PK), `user_id` (FK), `token_type` (`email_verify`, `password_reset`, `refresh`), `token_hash` (VARCHAR(128) UNIQUE), `expires_at`, `used_at`, `created_at`.

### `kyc_tier_limits`
- `tier` (SMALLINT PK — e.g. `0` = unverified/blocked, `1` = BVN or NIN + liveness approved)
- `per_transfer_limit_kobo` (BIGINT, NOT NULL)
- `daily_transfer_limit_kobo` (BIGINT, NOT NULL)
- `allow_virtual_account` (BOOLEAN, NOT NULL)
- `allow_disbursement` (BOOLEAN, NOT NULL)

### `kyc_verifications`
- `id` (UUID PK), `user_id` (FK), `provider` (`dojah`), `provider_reference` (VARCHAR(128)), `country` (VARCHAR(2)), `id_type` (`bvn`, `nin`), `id_number_masked` (VARCHAR(16) — e.g., `*******1234`, never log raw), `id_number_hash` (VARCHAR(128)), `status` (ENUM: `not_started`, `in_progress`, `pending_review`, `action_required`, `approved`, `rejected`), `liveness_status` (VARCHAR(32)), `rejection_reason` (TEXT nullable), `raw_summary_json` (JSONB, PII-scrubbed), `created_at`, `updated_at`.

### `virtual_accounts`
- `id` (UUID PK), `user_id` (FK, UNIQUE — one dedicated collection account per user in v1), `ledger_account_id` (FK -> `ledger_accounts.id`), `provider` (VARCHAR(32)), `provider_account_ref` (VARCHAR(128)), `account_number` (VARCHAR(20), UNIQUE), `account_name` (VARCHAR(150)), `bank_name` (VARCHAR(100)), `status` (ENUM: `pending`, `active`, `failed`), `created_at`, `updated_at`.

### `wallets`
- `id` (UUID PK), `user_id` (FK), `name` (VARCHAR(100)), `category` (ENUM: `savings`, `emergency`, `rent`, `bills`, `education`, `travel`, `investment`, `other`), `target_amount_kobo` (BIGINT nullable, `CHECK (target_amount_kobo IS NULL OR target_amount_kobo > 0)`), `description` (TEXT nullable), `deleted_at` (TIMESTAMPTZ nullable — soft delete only when balance == 0 and no pending txns), `created_at`, `updated_at`.

### `beneficiaries`
- `id` (UUID PK), `user_id` (FK), `name` (VARCHAR(100)), `category` (ENUM: `family`, `personal`, `rent`, `utilities`, `education`, `bills`, `other`), `bank_code` (VARCHAR(20)), `bank_name` (VARCHAR(100)), `account_number` (VARCHAR(20)), `account_name` (VARCHAR(150)), `narration` (VARCHAR(140) nullable), `deleted_at` (TIMESTAMPTZ nullable), `created_at`, `updated_at`.

### `split_rules`
- `id` (UUID PK), `user_id` (FK), `name` (VARCHAR(100)), `destination_type` (ENUM: `wallet`, `beneficiary`), `wallet_id` (FK nullable), `beneficiary_id` (FK nullable), `allocation_method` (ENUM: `fixed`, `percentage`), `amount_kobo` (BIGINT nullable), `percentage_bps` (INTEGER nullable — basis points, `100% = 10000`), `priority` (SMALLINT, `CHECK (priority BETWEEN 1 AND 10)`), `status` (ENUM: `draft`, `active`, `paused`), `deleted_at` (TIMESTAMPTZ nullable), `created_at`, `updated_at`.
- **Constraints:**
  - Destination XOR check: `(destination_type = 'wallet' AND wallet_id IS NOT NULL AND beneficiary_id IS NULL) OR (destination_type = 'beneficiary' AND beneficiary_id IS NOT NULL AND wallet_id IS NULL)`.
  - Method check: `(allocation_method = 'fixed' AND amount_kobo > 0 AND percentage_bps IS NULL) OR (allocation_method = 'percentage' AND percentage_bps > 0 AND percentage_bps <= 10000 AND amount_kobo IS NULL)`.
  - **One rule per destination:** Partial unique indexes on `(wallet_id) WHERE deleted_at IS NULL AND wallet_id IS NOT NULL` and `(beneficiary_id) WHERE deleted_at IS NULL AND beneficiary_id IS NOT NULL`.

---

## 3. Execution, Transfers, Webhooks & Audit Tables

### `incoming_credits`
- `id` (UUID PK), `user_id` (FK), `virtual_account_id` (FK), `provider` (VARCHAR(32)), `provider_tx_ref` (VARCHAR(128)), `amount_kobo` (BIGINT, `CHECK (amount_kobo > 0)`), `currency` (VARCHAR(3)), `status` (ENUM: `pending`, `confirmed`, `failed`), `ledger_transaction_id` (FK nullable), `confirmed_at` (TIMESTAMPTZ nullable), `created_at`.
- **Constraint:** `UNIQUE(provider, provider_tx_ref)` — prevents duplicate credits from replayed webhooks.

### `split_executions`
- `id` (UUID PK), `user_id` (FK), `incoming_credit_id` (FK -> `incoming_credits.id`, nullable for manual `Run Now`), `trigger_type` (ENUM: `automatic`, `manual`), `source_amount_kobo` (BIGINT), `total_allocated_kobo` (BIGINT), `remainder_kobo` (BIGINT), `status` (ENUM: `pending`, `successful`, `partially_completed`, `failed`), `created_at`, `completed_at` (TIMESTAMPTZ nullable).
- **Constraint:** Partial `UNIQUE(incoming_credit_id) WHERE incoming_credit_id IS NOT NULL` — guarantees a confirmed salary credit can trigger at most one automatic split execution.

### `split_execution_items`
- `id` (UUID PK), `split_execution_id` (FK), `split_rule_id` (FK), `destination_type`, `wallet_id` (nullable), `beneficiary_id` (nullable), `priority_snapshot` (SMALLINT), `allocation_method_snapshot` (VARCHAR(16)), `requested_amount_kobo` (BIGINT), `available_amount_kobo` (BIGINT), `allocated_amount_kobo` (BIGINT), `status` (ENUM: `pending`, `success`, `failed`, `skipped_insufficient_funds`, `skipped_limit_exceeded`), `skip_or_fail_reason` (TEXT nullable), `ledger_transaction_id` (FK nullable), `created_at`, `updated_at`.

### `transfers`
- `id` (UUID PK), `user_id` (FK), `split_execution_item_id` (FK nullable), `beneficiary_id` (FK), `provider` (VARCHAR(32)), `provider_reference` (VARCHAR(128) nullable), `idempotency_key` (VARCHAR(128), UNIQUE, NOT NULL), `amount_kobo` (BIGINT, `CHECK (amount_kobo > 0)`), `currency` (VARCHAR(3)), `status` (ENUM: `pending`, `retrying`, `success`, `failed`), `retry_count` (SMALLINT, default `0`), `failure_reason` (TEXT nullable), `reserve_ledger_tx_id` (FK), `settlement_ledger_tx_id` (FK nullable), `reversal_ledger_tx_id` (FK nullable), `created_at`, `updated_at`.

### `webhook_events`
- `id` (UUID PK), `provider` (VARCHAR(32)), `event_id` (VARCHAR(128)), `event_type` (VARCHAR(64)), `signature_valid` (BOOLEAN), `payload_json` (JSONB), `processed_at` (TIMESTAMPTZ nullable), `processing_error` (TEXT nullable), `created_at`.
- **Constraint:** `UNIQUE(provider, event_id)`.

### `audit_logs`
- `id` (UUID PK), `actor_user_id` (UUID nullable), `action` (VARCHAR(64) — e.g., `auth.login`, `kyc.submitted`, `rule.created`, `split.executed`, `transfer.initiated`), `resource_type` (VARCHAR(64)), `resource_id` (UUID nullable), `ip_address` (VARCHAR(45)), `details_json` (JSONB — masked, no secrets/PII), `created_at`.
