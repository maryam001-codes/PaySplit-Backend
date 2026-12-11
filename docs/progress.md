# PaySplit Backend — Progress

**Last updated:** 2026-12-11  
**Current branch:** `chore/deploy-and-docs`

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
- **Task 9 (`feat/dashboard-receipts-statements`):** Merged into `main` (`955b33c`).
- **Task 10 (`chore/deploy-and-docs`):**
  - Added database connectivity probe to `GET /health` (`app/api/health.py`, `tests/test_health.py`).
  - Added Render Blueprint (`render.yaml`) for FastAPI + PostgreSQL free tier.
  - Added `scripts/export_openapi.py`, exported `docs/openapi.json`, added `docs/postman_collection.json`, and `tests/test_openapi_export.py`.
  - Added `docs/tool_choice_writeup.md` and updated `README.md` with setup, architecture, curl examples, and Render deployment instructions.

## Remaining / User Actions
- Merge `chore/deploy-and-docs` into `main` and push to GitHub.
- Deploy Blueprint on Render (`render.yaml`) with live sandbox keys (`PAYMENT_PROVIDER=paystack` + `PAYSTACK_SECRET_KEY`, `DOJAH_*`, `RESEND_API_KEY`).
- Record 3–5 minute end-to-end demo video.
