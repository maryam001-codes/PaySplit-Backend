# PaySplit-Backend

API for automated salary splitting (Nigeria). A verified user receives a dedicated virtual salary collection account; confirmed pay-ins trigger deterministic split rules across internal double-entry **Wallets** and external **Beneficiaries**, with full auditability, idempotent payouts, reconciliation, JSON receipts, and CSV statements.

## Architecture Overview

- **API Layer (`app/api/v1/`):** FastAPI routers for Auth, Profile & KYC, Salary Account, Wallets, Beneficiaries, Split Rules & Preview, Split Executions (`Run Now`), Transfers & Reconciliation, Dashboard, Transactions/Receipts/CSV, Webhooks, and env-gated Sandbox Simulation.
- **Core Services (`app/services/`):** Vendor-independent `LedgerService` (double-entry, `BIGINT` kobo), `SplitMath` + `SplitEngine`, `TransferService`, `PayInService`, `KycService`, `WalletService`, `BeneficiaryService`, `StatementService`, and `AuditService`.
- **Provider Ports & Adapters (`app/ports/`, `app/adapters/`):**
  - `PaymentProvider` -> `PaystackAdapter` (selected test-mode provider) / `HePaidAdapter` (documented contract; test virtual-account flow unconfirmed)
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
provider's simulation operation; it is not a real deposit. HePaid's published
docs do not describe an API deposit-simulation operation, so that route is not
a verified HePaid deposit flow. Test virtual-account availability and transfer
settlement must also be confirmed with the provider.

## Run Tests

```bash
python -m pip install -r requirements-dev.txt
pytest -q --tb=short
```

## Deploy to Render (Free Tier)

This repo includes [render.yaml](render.yaml) for a free FastAPI service and
free PostgreSQL database, both in Frankfurt. The Blueprint pins Python to
3.12.10, installs runtime dependencies with
`pip install -r requirements.txt`, then starts with
`alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
The health check is `/health`.

The Blueprint uses Paystack Test Mode because HePaid's published docs do not
confirm test-mode NGN virtual accounts or deposit simulation. Render supplies
`DATABASE_URL` from the linked database and generates `JWT_SECRET_KEY`.
Configure provider credentials in Render's environment settings; never put
real credential values in this repository. Use the database's **Internal
Database URL** and keep the service and database in the same region. The
application normalizes Render's Postgres URL for psycopg 3 and requires TLS
with `sslmode=require` on Render.
