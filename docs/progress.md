# PaySplit Backend — Progress

**Last updated:** 2026-12-11  
**Current branch:** `feat/database-and-ledger`

## Completed
- **Planning phase (`docs/project-planning`):** Merged into `main` (`51d6568`).
- **Task 1 (`chore/project-set-up`):** Merged into `main` (`f35cdbc`).
- **Task 2 (`feat/payment-provider-smoke-test`):** Merged into `main` (`2f00003`).
- **Task 3 (`feat/database-and-ledger`):**
  - Added SQLAlchemy 2.0 session/engine setup (`app/db/base.py`, `app/db/session.py`) with `postgres://` -> `postgresql+psycopg://` normalization.
  - Added all core ORM models (`app/models/enums.py`, `user.py`, `kyc.py`, `destination.py`, `split.py`, `transfer.py`, `ledger.py`) with PostgreSQL check constraints and partial unique indexes.
  - Initialized Alembic (`alembic.ini`, `alembic/env.py`, `alembic/versions/0001_initial_schema.py`) with `kyc_tier_limits` (tier 0/1) and system clearing ledger account seeds.
  - Implemented `LedgerService` (`app/services/ledger_service.py`) enforcing balanced `BIGINT` kobo double-entry postings, positive amounts, idempotency keys, row locking, and derived balances.
  - Added unit tests (`tests/test_ledger_service.py`); full suite passes (`18 passed`).

## Next Task
- **Task 4 (`feat/auth-and-email`):** Implement `EmailProvider` port + `ResendAdapter`, `audit_service.py`, auth endpoints (`/auth/register`, `/auth/verify-email`, `/auth/login`, `/auth/refresh`, password reset), JWT dependencies, and rate limiting.

## Blockers / Notes
- Live PostgreSQL (`alembic upgrade head`) was not run locally because PostgreSQL is not installed on this machine; `psycopg[binary]` download also timed out over PyPI and should be verified when connecting to Render/Neon PostgreSQL.
