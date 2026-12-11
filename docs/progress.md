# PaySplit Backend — Progress

**Last updated:** 2026-12-11  
**Current branch:** `feat/kyc-and-virtual-account`

## Completed
- **Planning phase (`docs/project-planning`):** Merged into `main` (`51d6568`).
- **Task 1 (`chore/project-set-up`):** Merged into `main` (`f35cdbc`).
- **Task 2 (`feat/payment-provider-smoke-test`):** Merged into `main` (`2f00003`).
- **Task 3 (`feat/database-and-ledger`):** Merged into `main` (`4cab918`).
- **Task 4 (`feat/auth-and-email`):** Merged into `main` (`d99067a`).
- **Task 5 (`feat/kyc-and-virtual-account`):**
  - Added `VerificationProvider` port (`app/ports/verification.py`), `DojahAdapter` (`app/adapters/verification/dojah.py`), and `RegionKycRouter` (`app/adapters/verification/router.py`).
  - Added profile, KYC, virtual account, and expected salary date schemas (`app/schemas/kyc.py`), `KycService` (`app/services/kyc_service.py`), and `AccountService` (`app/services/account_service.py`).
  - Added `/api/v1/profile`, `/api/v1/kyc/*`, `/api/v1/webhooks/kyc/dojah`, and `/api/v1/salary-account/*` endpoints and registered routers in `app/main.py`.
  - Added unit and integration tests (`tests/test_verification_port.py`, `tests/test_dojah_adapter.py`, `tests/test_kyc_and_account_api.py`); full suite passes.

## Next Task
- **Task 6 (`feat/wallets-beneficiaries-rules`):** Implement Wallets CRUD (with wallet-to-salary internal ledger move), Beneficiaries CRUD (with bank lookup & masked account numbers), Split Rules CRUD (one rule per destination, validation, priority), and `POST /api/v1/split-rules/preview`.
