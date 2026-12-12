# PaySplit Backend — Progress

**Last updated:** 2026-12-12
**Current branch:** `main`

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
- Push the local deployment-fix commit to `main`, then manually deploy on Render.
- Render Blueprint uses Frankfurt, Python 3.12.10, Paystack Test Mode, a generated JWT key, and the linked Internal Database URL.
- Render build installs runtime dependencies; the start command runs migrations then Uvicorn. Render database URLs normalize to psycopg 3 and require TLS with `sslmode=require`.
- The Render migration failure was caused by inserting strings into PostgreSQL's native `ledger_account_type` enum. The migration now explicitly casts seed values to that enum.
- Validated production-required `DATABASE_URL` and `JWT_SECRET_KEY` settings; provider secrets remain optional for API startup.
- Full local tests pass (56 tests). PostgreSQL offline migration SQL generation passes and includes explicit enum casts.
- Local Uvicorn `/health` and `/docs` returned HTTP 200 using an isolated in-memory SQLite database. This does not verify Render PostgreSQL connectivity.
- A real PostgreSQL migration was not run: local `.env` resolves to a non-local database URL, so no remote or unknown database was modified.
- HePaid's docs are reachable; its API adapter now follows documented paths, idempotency, lookup and signature requirements. NGN test virtual accounts/deposit simulation remain unconfirmed, and the app does not send BVN/NIN to HePaid.
- `requirements.txt` contains runtime dependencies; pytest is isolated in `requirements-dev.txt`. The sandbox smoke script checks test-key prefixes and never displays account numbers or raw provider errors.
- Do not mark the deployment complete until Render logs confirm migration success, the service health check passes, and the selected provider test flow is verified.
