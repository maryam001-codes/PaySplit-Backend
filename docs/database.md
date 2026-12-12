# PaySplit Backend — Database & Double-Entry Ledger Design

**Database:** PostgreSQL 14+ (tested on 19 locally and on Render's managed PostgreSQL). Tests also run on SQLite, where PostgreSQL-only features (triggers, advisory locks) are skipped or emulated.  
**Migrations:** Alembic, run on every deploy (`alembic upgrade head`):

| Revision | Contents |
|---|---|
| `0001_initial_schema` | All core tables, enums, check constraints, partial unique indexes; seeds the three system ledger accounts and `kyc_tier_limits` (tier 0 and tier 1) |
| `0002_notifications` | `notifications` table + index `ix_notifications_user_created (user_id, created_at)` |
| `0003_ledger_immutability` | PL/pgSQL function `paysplit_block_ledger_mutation` + `BEFORE UPDATE OR DELETE` triggers `ledger_entries_immutable` and `ledger_transactions_immutable` |

Every migration has a working `downgrade`. Upgrade → downgrade → upgrade and offline `--sql` generation are tested.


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
- **Immutability:** `ledger_entries` and `ledger_transactions` are never updated or deleted. Two layers enforce it: an ORM event guard that raises `LedgerImmutableError`, and the migration-0003 database trigger, which also stops raw SQL. Reversals create a new `ledger_transaction` with opposite entries.

### Postings per flow

| `tx_type` | Debit | Credit | Created by |
|---|---|---|---|
| `salary_payin` | `system_payin_clearing` | `user_salary_collection` | Confirmed pay-in webhook |
| `wallet_allocation` | `user_salary_collection` | `user_wallet` | Split item to a wallet |
| `payout_reserve` | `user_salary_collection` | `system_payout_clearing` | Split item to a beneficiary, before calling the provider |
| `payout_settle` | `system_payout_clearing` | `system_external_settled` | Transfer confirmed `success` |
| `payout_reversal` | `system_payout_clearing` | `user_salary_collection` | Transfer `failed` / reversed |
| `wallet_to_salary` | `user_wallet` | `user_salary_collection` | `POST /wallets/{id}/move-to-salary` |

Because a beneficiary payout is reserved first, money in flight is never counted as available. A failed payout always returns to the collection account.

### Worked example (₦600,000 salary, rules from the brief)

| Ledger transaction | Entries | Collection balance after |
|---|---|---|
| `salary_payin` 60,000,000 | Dr payin_clearing / Cr collection | 60,000,000 |
| `wallet_allocation` 6,000,000 (10% tithe) | Dr collection / Cr tithe wallet | 54,000,000 |
| `payout_reserve` 10,000,000 (Mum) | Dr collection / Cr payout_clearing | 44,000,000 |
| `payout_reserve` 5,000,000 (Brother) | Dr collection / Cr payout_clearing | 39,000,000 |
| `wallet_allocation` 20,000,000 (Savings) | Dr collection / Cr savings wallet | 19,000,000 (remainder) |
| `payout_settle` ×2 on success webhooks | Dr payout_clearing / Cr external_settled | 19,000,000 |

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
- `id` (UUID PK), `actor_user_id` (UUID nullable), `action` (VARCHAR(64), e.g. `auth.login`, `kyc.submitted`, `rule.created`, `split.executed`, `transfer.initiated`, `profile.data_exported`), `resource_type` (VARCHAR(64)), `resource_id` (UUID nullable), `ip_address` (VARCHAR(45)), `details_json` (JSONB, masked, no secrets or PII), `created_at`.

### `notifications` (migration 0002)
- `id` (UUID PK), `user_id` (FK → `users.id`, `ON DELETE CASCADE`), `type` (VARCHAR(50), e.g. `split.executed`, `transfer.failed`, `kyc.approved`, `kyc.rejected`, `security.login`), `title` (VARCHAR(200)), `body` (VARCHAR(1000)), `read_at` (TIMESTAMPTZ nullable), `created_at`.
- **Index:** `ix_notifications_user_created (user_id, created_at)`.

---

## 4. Seed data (migration 0001)

| Table | Rows |
|---|---|
| `ledger_accounts` | One each of `system_payin_clearing`, `system_payout_clearing`, `system_external_settled` (no `user_id`) |
| `kyc_tier_limits` | Tier 0: limits 0/0, no virtual account, no disbursement. Tier 1: per transfer 100,000,000 kobo (₦1,000,000), daily 500,000,000 kobo (₦5,000,000), virtual account and disbursement allowed |

---

## 5. Where each guarantee lives

| Guarantee | Database mechanism | Application mechanism |
|---|---|---|
| One split per salary credit | Partial unique `split_executions(incoming_credit_id)` | Row lock on the credit; scheduler advisory lock |
| No double credit | `UNIQUE(provider, provider_tx_ref)` on `incoming_credits` | `already_credited` response |
| Duplicate webhook harmless | `UNIQUE(provider, event_id)` on `webhook_events` | `already_processed` response |
| No double payout | `UNIQUE(idempotency_key)` on `transfers` | Key sent to provider; reconcile before retry |
| Ledger postings happen once | `UNIQUE(idempotency_key)` on `ledger_transactions` | Reposting returns the existing transaction |
| No concurrent over-allocation | `SELECT … FOR UPDATE` on the collection ledger account | Remaining funds tracked within the lock |
| Ledger append-only | Trigger (0003) | ORM guard |
| Valid rules | Check constraints (XOR destination, method, priority 1–10), partial unique per destination | Percentage total ≤ 100%, KYC to activate |
| Positive amounts | `CHECK (amount_kobo > 0)` on entries, credits, transfers | Pydantic `gt=0` |
