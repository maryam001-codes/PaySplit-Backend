# PaySplit Backend — Testing

**Framework:** pytest with FastAPI `TestClient`.
**Suite size:** 73 tests in `tests/`.

## 1. How to run

```bash
pytest -q --tb=short                 # default: in-memory SQLite, no network, ~1 minute
pytest -q -x --tb=short              # stop at first failure while debugging
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/paysplit_test pytest -q   # real PostgreSQL
```

- `tests/db_utils.py::make_test_engine()` uses `TEST_DATABASE_URL` when set, otherwise SQLite. It drops and recreates every table per test, so **point `TEST_DATABASE_URL` only at a throwaway database**.
- **Last results:** 73 passed on SQLite. The suite also ran green on PostgreSQL 19, where the PostgreSQL-only checks (enum values, partial indexes, triggers, advisory lock) are exercised. Running on PostgreSQL caught two real bugs SQLite hid: an enum value mismatch and a migration seed missing `created_at`.
- Provider HTTP calls are mocked in the automated suite, so tests are fast and need no keys. Real sandboxes are checked separately (§3).

## 2. What each file covers

| File | Focus |
|---|---|
| `test_split_engine_and_payin.py` | Split math (fixed + %, floor rounding, priority and tie order, skip on insufficient funds, remainder); signed pay-in webhook → credit → ledger → split → transfer; duplicate event id; same deposit under a new event id; run-now; tier-limit skip; data export masking |
| `test_ledger_service.py` | Balanced postings, rejection of unbalanced or non-positive postings, derived balances, idempotency key reuse, immutability guard |
| `test_transfers_and_reconciliation.py` | Monotonic webhook status (no backwards moves), reversal returns funds, reconcile, retry reconciles first and never double-pays |
| `test_smtp_and_scheduler.py` | SMTP adapter (STARTTLS / SSL, no secret leakage); scheduler recovers unsplit credits, reconciles stale transfers; scheduler endpoint token (404 unset / 401 wrong) |
| `test_rules_api.py` | Rule CRUD, XOR destination, value ranges, priority 1–10, one rule per destination, percentage total ≤ 100%, KYC to activate, preview |
| `test_wallets_api.py`, `test_beneficiaries_api.py` | CRUD, ownership 404s, soft delete, move-to-salary, bank-name resolution |
| `test_auth_api.py` | Register, duplicate email, verify, resend, login, refresh rotation and replay rejection, forgot/reset, rate limits, spoof-proof client IP |
| `test_kyc_and_account_api.py` | KYC start (masked/hashed ID), Dojah webhook signature, tier upgrade, gating (403 before KYC), provisioning BVN must match KYC |
| `test_reporting_api.py` | Dashboard, transactions filters and pagination, receipts, CSV statement, notifications |
| `test_paystack_adapter.py`, `test_hepaid_adapter.py`, `test_dojah_adapter.py`, `test_resend_adapter.py` | Request shapes, error mapping, webhook signature verification, event normalization |
| `test_payment_port.py`, `test_verification_port.py` | Port contracts and region router |
| `test_security.py`, `test_logging.py` | Password hashing, JWT, masking, log redaction |
| `test_config.py` | Production validation, database URL normalization (psycopg 3, sslmode) |
| `test_migrations.py` | Alembic metadata matches models; revision chain |
| `test_health.py` | `/` and `/health` |
| `test_openapi_export.py` | Committed `docs/openapi.json` matches the app; Postman collection covers every endpoint |

## 3. Checks against real services (manual, recorded in providers.md)

| Check | How | Last result |
|---|---|---|
| Payment provider | `python -m scripts.smoke_payment` | Paystack: key valid, banks and balance 200; dedicated account blocked until Paystack enables it. HePaid: virtual account created (Active) |
| Paystack webhook on the live service | Signed test event to `/api/v1/webhooks/payments/paystack` | 200 `ignored_event_type` (signature accepted); unsigned → 401 |
| Dojah | BVN lookup with sandbox test BVN | 200 |
| ZeptoMail SMTP | Real test email | Accepted and delivered |
| Live API | Scripted run against the Render URL | 23/24 checks passed. The remaining one was a wrong expectation in the check itself, not an app bug |
| Migrations on PostgreSQL | upgrade → downgrade → upgrade, offline `--sql`, trigger blocks UPDATE/DELETE | All passed |

## 4. Not automated

- Real concurrent requests (two `run-now` calls at the same instant). The guarantees come from row locks and unique indexes, which are covered at the constraint level.
- End-to-end real pay-in. The payment sandboxes offer no deposit API, and Paystack's dedicated account is not yet enabled.
