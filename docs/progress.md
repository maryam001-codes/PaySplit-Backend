# PaySplit Backend — Progress

**Last updated:** 2026-12-10  
**Current branch:** `feat/payment-provider-smoke-test`

## Completed
- **Planning phase (`docs/project-planning`):** Merged into `main` (`51d6568`).
- **Task 1 (`chore/project-set-up`):** Merged into `main` (`f35cdbc`).
- **Task 2 (`feat/payment-provider-smoke-test`):**
  - Defined `PaymentProvider` port and normalized models (`app/ports/payment.py`) with unit tests (`tests/test_payment_port.py`).
  - Implemented `HePaidAdapter` (`app/adapters/payments/hepaid.py`) and `scripts/smoke_payment.py`.
  - Verified Paystack official docs (`docs/providers.md`) and implemented `PaystackAdapter` (`app/adapters/payments/paystack.py`) + `get_payment_provider` factory (`app/adapters/payments/factory.py`) with unit tests (`tests/test_paystack_adapter.py`).

## Next Task
- **Task 3 (`feat/database-and-ledger`):** Add SQLAlchemy 2.0 models (`docs/database.md`), Alembic setup + initial migration, `kyc_tier_limits` seed, and `ledger_service.py` with PostgreSQL tests.

## Blockers / Notes
- Live sandbox smoke test (`python -m scripts.smoke_payment`) requires `.env` with `HEPAID_SECRET_KEY` (or `PAYSTACK_SECRET_KEY` with `PAYMENT_PROVIDER=paystack`). `https://hepaid-docs.tobee.dev/` remains unreachable via DNS.
