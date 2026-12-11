# PaySplit Backend — Progress

**Last updated:** 2026-12-11  
**Current branch:** `feat/dashboard-receipts-statements`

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
- **Task 9 (`feat/dashboard-receipts-statements`):**
  - Added reporting schemas (`app/schemas/reporting.py`) and `StatementService` (`app/services/statement_service.py`) with month-end expected salary clamping, ledger-derived dashboard totals, split history, transaction filtering, JSON receipts, and CSV statement export.
  - Added `/api/v1/dashboard` (`app/api/v1/dashboard.py`), `GET /api/v1/splits` & `GET /api/v1/splits/{id}` (`app/api/v1/splits.py`), and `/api/v1/transactions`, `/api/v1/transactions/{id}/receipt`, `/api/v1/statements/export.csv` (`app/api/v1/transactions.py`).
  - Added tests (`tests/test_reporting_api.py`); full suite passes.

## Next Task
- **Task 10 (`chore/deploy-and-docs`):** Final security/health hardening (`/health` DB check), export OpenAPI spec + Postman/curl collection, write `README.md` + tool-choice writeup, verify `psycopg[binary]` & PostgreSQL deployment readiness for Render.
