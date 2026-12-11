# PaySplit Backend — Progress

**Last updated:** 2026-12-11  
**Current branch:** `feat/auth-and-email`

## Completed
- **Planning phase (`docs/project-planning`):** Merged into `main` (`51d6568`).
- **Task 1 (`chore/project-set-up`):** Merged into `main` (`f35cdbc`).
- **Task 2 (`feat/payment-provider-smoke-test`):** Merged into `main` (`2f00003`).
- **Task 3 (`feat/database-and-ledger`):** Merged into `main` (`4cab918`).
- **Task 4 (`feat/auth-and-email`):**
  - Added `EmailProvider` port (`app/ports/email.py`), `ResendAdapter` (`app/adapters/email/resend.py`), and factory with unit tests (`tests/test_resend_adapter.py`).
  - Added `AuditService` (`app/services/audit_service.py`), scrypt password hashing + HS256 JWT + token hashing + PII masking (`app/core/security.py`), and sliding-window rate limiter (`app/core/rate_limit.py`) with unit tests (`tests/test_security.py`).
  - Added auth schemas (`app/schemas/auth.py`), `AuthService` (`app/services/auth_service.py`), FastAPI auth/verified-email/KYC-approved dependencies (`app/core/dependencies.py`), and `/api/v1/auth/*` endpoints (`app/api/v1/auth.py`).
  - Added integration tests (`tests/test_auth_api.py`); full suite passes.

## Next Task
- **Task 5 (`feat/kyc-and-virtual-account`):** Implement `VerificationProvider` port, `RegionKycRouter`, `DojahAdapter` (BVN/NIN + liveness + HMAC-SHA256 webhook), `/profile`, `/kyc/start`, `/kyc/status`, `/webhooks/kyc/dojah`, and `/salary-account/provision` + expected salary date endpoints.
