# PaySplit Backend — Progress

**Last updated:** 2026-12-11  
**Current branch:** `feat/split-engine-and-payin`

## Completed
- **Planning phase (`docs/project-planning`):** Merged into `main` (`51d6568`).
- **Task 1 (`chore/project-set-up`):** Merged into `main` (`f35cdbc`).
- **Task 2 (`feat/payment-provider-smoke-test`):** Merged into `main` (`2f00003`).
- **Task 3 (`feat/database-and-ledger`):** Merged into `main` (`4cab918`).
- **Task 4 (`feat/auth-and-email`):** Merged into `main` (`d99067a`).
- **Task 5 (`feat/kyc-and-virtual-account`):** Merged into `main` (`dfa4071`).
- **Task 6 (`feat/wallets-beneficiaries-rules`):** Merged into `main` (`e0897d7`).
- **Task 7 (`feat/split-engine-and-payin`):**
  - Added split execution schemas (`app/schemas/split.py`) and `SplitEngine` (`app/services/split_engine.py`) with row locking, KYC tier caps, double-entry wallet/payout-reserve postings, and summary emails.
  - Added `PayInService` (`app/services/payin_service.py`) and `POST /api/v1/webhooks/payments/{provider}` with signature verification, `webhook_events` + `incoming_credits` idempotency, and minimum credit threshold.
  - Added `POST /api/v1/splits/run-now` (`app/api/v1/splits.py`) and env-gated `POST /api/v1/sandbox/simulate-payin` (`app/api/v1/sandbox.py`).
  - Added integration tests (`tests/test_split_engine_and_payin.py`); full suite passes.

## Next Task
- **Task 8 (`feat/transfers-and-reconciliation`):** Implement `TransferService` (transfer webhook settlement/reversal, monotonic status guards, `get_transfer_status` reconciliation before retry) and `workers/scheduler.py` safety net for missed credits and stale pending transfers.
