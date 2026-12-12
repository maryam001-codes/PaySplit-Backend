# PaySplit-Backend

API for automated salary splitting (Nigeria). A verified user receives a dedicated virtual salary collection account; confirmed pay-ins trigger deterministic split rules across internal double-entry **Wallets** and external **Beneficiaries**, with full auditability, idempotent payouts, reconciliation, JSON receipts, and CSV statements.

## Architecture Overview

- **API Layer (`app/api/v1/`):** FastAPI routers for Auth, Profile & KYC, Salary Account, Wallets, Beneficiaries, Split Rules & Preview, Split Executions (`Run Now`), Transfers & Reconciliation, Dashboard, Transactions/Receipts/CSV, Webhooks, and env-gated Sandbox Simulation.
- **Core Services (`app/services/`):** Vendor-independent `LedgerService` (double-entry, `BIGINT` kobo), `SplitMath` + `SplitEngine`, `TransferService`, `PayInService`, `KycService`, `WalletService`, `BeneficiaryService`, `StatementService`, and `AuditService`.
- **Provider Ports & Adapters (`app/ports/`, `app/adapters/`):**
  - `PaymentProvider` -> `HePaidAdapter` (default; test virtual accounts verified) / `PaystackAdapter` (fallback)
  - `VerificationProvider` -> `RegionKycRouter` -> `DojahAdapter` (`NG`: BVN or NIN + liveness)
  - `EmailProvider` -> `ResendAdapter`
- **Safety-Net Worker (`app/workers/scheduler.py`):** Recovers confirmed unsplit credits and reconciles stale pending transfers.

## Local Setup

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
python -m pip install --default-timeout=60 -r requirements-dev.txt
cp .env.example .env
```

Update `.env` with your PostgreSQL `DATABASE_URL`, `JWT_SECRET_KEY`, and sandbox credentials (`PAYMENT_PROVIDER=paystack` with `PAYSTACK_SECRET_KEY`, `DOJAH_*`, and optionally `RESEND_API_KEY`). Do not use live provider keys for testing.

Run database migrations:

```bash
alembic upgrade head
```

## Run API & Exercise Endpoints

```bash
uvicorn app.main:app --reload
```

- Health check (with DB probe): `GET http://127.0.0.1:8000/health`
- Interactive OpenAPI docs: `GET http://127.0.0.1:8000/docs`
- Exported OpenAPI spec: [docs/openapi.json](docs/openapi.json) (`python -m scripts.export_openapi`)
- Postman collection: [docs/postman_collection.json](docs/postman_collection.json)
- Tool-choice writeup: [docs/tool_choice_writeup.md](docs/tool_choice_writeup.md)

New in this version: in-app notifications (`GET /api/v1/notifications`, mark read), and
`POST /api/v1/salary-account/provision` taking `{"id_type": "bvn", "id_number": "..."}` for HePaid.
That number must match the identity verified at KYC and is never stored.
A demo walkthrough is in [docs/demo-script.md](docs/demo-script.md).

### Sandbox Test Flow

```bash
# 1. Health check
curl http://127.0.0.1:8000/health

# 2. Register & login
curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"first_name":"Ada","last_name":"Lovelace","email":"ada@example.com","password":"Password123!","confirm_password":"Password123!"}'

# 3. Optional provider sandbox check; this can create provider-side test records.
python -m scripts.smoke_payment
```

The sandbox simulate-pay-in endpoint is available only when
`ENABLE_SANDBOX_SIMULATION=true` outside production. It calls the selected
provider's simulation operation; neither HePaid nor Paystack offers one, so it
returns 502. It is not a deposit. HePaid test-mode virtual accounts were
verified against the real sandbox. How to deposit into one and whether test
transfers settle are not documented, and are unconfirmed.

## Run Tests

```bash
python -m pip install -r requirements-dev.txt
pytest -q --tb=short
```

## Deploy to Render (Free Tier)

[render.yaml](render.yaml) defines a free web service and a free PostgreSQL database, both in Frankfurt.

| Setting | Value |
|---|---|
| Python | 3.12.10 (`.python-version`; Render otherwise picks 3.14) |
| Build command | `pip install -r requirements.txt` |
| Start command | `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` (returns 503 when the database is unreachable) |

Only `DATABASE_URL` and `JWT_SECRET_KEY` are required to boot; each fails with a one-line error naming it.
On Render, `DATABASE_URL` must be the database's **Internal Database URL**. The app switches it to
psycopg 3 and uses TLS when offered (`sslmode=prefer`; `require` for external `*.render.com` hosts).
Provider keys are optional at boot; a feature whose key is missing returns a clear error instead.

**Pay-cycle scheduler.** Splits run as soon as a signed pay-in webhook arrives, and on `POST /api/v1/splits/run-now`.
A backstop loop (`SCHEDULER_INTERVAL_SECONDS=300`) splits any confirmed credit that was missed and reconciles stale
transfers. Render's free instance sleeps when idle, so also point a free cron service (for example cron-job.org) at
`POST /api/v1/internal/scheduler/run` with the header `X-Scheduler-Token: <SCHEDULER_TOKEN>`. A database lock plus a
unique constraint per credit mean a split never runs twice.

**Webhooks.** After the first successful deploy, add `https://<service>.onrender.com/api/v1/webhooks/payments/hepaid`
in the HePaid console (Products, then Webhooks, then Add endpoint, mode Test), then set the `whsec_` value as `HEPAID_WEBHOOK_SECRET`.
Signatures are checked over the raw request body.

Run the tests against a disposable PostgreSQL database with `TEST_DATABASE_URL=postgresql://... pytest`.
