# PaySplit Backend — Progress

**Last updated:** 2026-12-11  
**Current branch:** `feat/wallets-beneficiaries-rules`

## Completed
- **Planning phase (`docs/project-planning`):** Merged into `main` (`51d6568`).
- **Task 1 (`chore/project-set-up`):** Merged into `main` (`f35cdbc`).
- **Task 2 (`feat/payment-provider-smoke-test`):** Merged into `main` (`2f00003`).
- **Task 3 (`feat/database-and-ledger`):** Merged into `main` (`4cab918`).
- **Task 4 (`feat/auth-and-email`):** Merged into `main` (`d99067a`).
- **Task 5 (`feat/kyc-and-virtual-account`):** Merged into `main` (`dfa4071`).
- **Task 6 (`feat/wallets-beneficiaries-rules`):**
  - Added Wallets CRUD, delete guard, and internal `move-to-salary` double-entry transfer (`app/schemas/wallet.py`, `app/services/wallet_service.py`, `app/api/v1/wallets.py`).
  - Added Beneficiaries CRUD with `PaymentProvider` bank account lookup and masked account numbers (`app/schemas/beneficiary.py`, `app/services/beneficiary_service.py`, `app/api/v1/beneficiaries.py`).
  - Added shared `split_math.py`, Split Rules CRUD (one rule per destination, KYC activation gate, >100% active percentage cap), and `POST /api/v1/split-rules/preview` (`app/schemas/rule.py`, `app/services/rule_service.py`, `app/api/v1/rules.py`).
  - Added integration and unit tests (`tests/test_wallets_api.py`, `tests/test_beneficiaries_api.py`, `tests/test_rules_api.py`).

## Next Task
- **Task 7 (`feat/split-engine-and-payin`):** Implement `split_engine.py`, `POST /webhooks/payments/{provider}` (signature check + `webhook_events` & `incoming_credits` idempotency), `POST /splits/run-now`, and env-gated `POST /sandbox/simulate-payin`.
