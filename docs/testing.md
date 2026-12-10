# PaySplit Backend — Testing Strategy

**Framework:** Pytest + `httpx`  
**Command:** `pytest -q --tb=short` (or `-x` when debugging)  
**Database:** Real PostgreSQL test database (never SQLite, so `SELECT ... FOR UPDATE`, partial unique indexes, and `BIGINT` checks are tested authentically).

---

## 1. Unit Tests (`tests/unit/`)
Pure, fast, no-network tests for financial correctness:
- **Split Engine Math:**
  - Mixed fixed + percentage rules (percentage calculated on original confirmed salary, not remaining balance).
  - Floor rounding to integer kobo (`(salary_kobo * percentage_bps) // 10000`) never exceeds available funds; sub-kobo remainder stays in collection account.
  - Priority ordering (`1..10` ascending) and deterministic tie-breaking (`created_at ASC, id ASC`).
  - Insufficient funds: rule is skipped completely (never partially fulfilled), `requested_amount_kobo` & `available_amount_kobo` recorded, subsequent smaller rules still evaluated.
  - Validation: reject `amount_kobo <= 0`, `percentage_bps <= 0` or `> 10000`, active percentage sum `> 10000`, duplicate rule per destination.
- **Double-Entry Ledger Invariants:**
  - Every `ledger_transaction` satisfies `SUM(debits) == SUM(credits)` and `amount_kobo > 0`.
  - Derived balances match expected sums across credits, wallet allocations, wallet-to-salary moves, payout reserves, and payout reversals.

---

## 2. Integration Tests (`tests/integration/`)
Tested against FastAPI + PostgreSQL (with adapter boundaries faked only in automated CI/offline tests, while real sandboxes are verified via live smoke tests):
- **Auth & Security:** Registration, email verification token expiry/reuse, JWT auth, password reset, rate limiting on auth/resend, IDOR protection (user A cannot read/mutate user B's wallets, rules, or transactions), PII masking in responses/logs.
- **KYC Gating & Tier Limits:**
  - Unverified user can create draft wallets, beneficiaries, and rules.
  - Unverified user is rejected (`403`) on virtual account provisioning, rule activation, and `Run Now`.
  - Tier limits (`kyc_tier_limits`) block or skip transfers exceeding per-transfer or daily caps.
- **Idempotency & Webhooks:**
  - Invalid webhook signature rejected (`401`/`400`).
  - Duplicate pay-in webhook (`same event_id` or `same provider_tx_ref`) returns `200` without double-crediting or double-splitting.
  - Duplicate/out-of-order transfer webhook never moves a finalized `success` or `failed` transfer backwards.
  - Failed transfer posts reversing ledger entry returning funds to the collection account.
  - Pending transfer reconciliation checks `get_transfer_status()` before any retry.
- **Concurrency:**
  - Concurrent `Run Now` requests or simultaneous webhook + scheduler run cannot double-allocate the same funds (enforced by `SELECT ... FOR UPDATE` and `UNIQUE(incoming_credit_id)`).
- **Receipts & Statements:**
  - JSON receipt matches authoritative `ledger_transactions` and `transfers`.
  - CSV statement totals reconcile with transaction history.

---

## 3. Live Sandbox Smoke Tests (`scripts/` or manual Pytest `-m sandbox`)
Per `CLAUDE.md`, final integrations use **real provider sandboxes** (not mocked):
1. **HePaid Smoke Test (Task 2):** Create virtual account -> simulate pay-in -> initiate transfer -> receive/verify webhook signature. *(Triggers Paystack fallback verification if HePaid cannot complete all four.)*
2. **Dojah Sandbox Smoke Test:** Submit test BVN (`22222222222`) / NIN (`70123456789`) -> verify `x-dojah-signature` webhook handling.
3. **Resend Smoke Test:** Send verification/receipt email to `delivered@resend.dev`.
4. **End-to-End Live Flow (for 3–5 min Demo):** Register -> verify email -> complete KYC -> provision virtual account -> simulate pay-in -> verify split execution, wallet balances, beneficiary transfer, receipt, and CSV statement on the deployed Render URL.
