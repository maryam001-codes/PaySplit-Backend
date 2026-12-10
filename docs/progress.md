# PaySplit Backend — Progress

**Last updated:** 2026-12-10  
**Current branch:** `chore/project-setup`

## Completed
- **Planning phase:** Created `docs/requirements.md`, `docs/providers.md`, `docs/decisions.md`, `docs/architecture.md`, `docs/database.md`, `docs/testing.md`, and `docs/roadmap.md`.
- **Task 1 (`chore/project-setup`):**
  - Initialized FastAPI app structure (`app/main.py`, `app/core/config.py`, `app/core/logging.py`, `app/api/health.py`).
  - Added `requirements.txt`, `.env.example`, and updated `.gitignore` (ignoring `.env`, `.venv/`, `docs/source`, `CLAUDE.md`).
  - Added Pytest tests in `tests/test_health.py` (`2 passed`).

## Next Task
- **Task 2 (`feat/payment-provider-smoke-test`):** Define `PaymentProvider` port (`app/ports/payment.py`), implement `HePaidAdapter`, and run the live sandbox smoke test (create virtual account, simulate pay-in, send transfer, verify webhook signature) using `HEPAID_SECRET_KEY` from `.env`. Fallback to Paystack if HePaid is unreachable/unsupported.

## Blockers / Notes
- `https://hepaid-docs.tobee.dev/` could not be resolved during planning; Task 2 smoke test will verify whether the HePaid API/docs are reachable from the environment or if Paystack fallback is needed.
