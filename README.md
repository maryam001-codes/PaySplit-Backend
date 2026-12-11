# PaySplit-Backend

API for automated salary splitting (Nigeria). A verified user receives a dedicated virtual salary collection account; confirmed pay-ins trigger deterministic split rules across internal double-entry **Wallets** and external **Beneficiaries**, with full auditability, idempotent payouts, reconciliation, JSON receipts, and CSV statements.

## Architecture Overview

- **API Layer (`app/api/v1/`):** FastAPI routers for Auth, Profile & KYC, Salary Account, Wallets, Beneficiaries, Split Rules & Preview, Split Executions (`Run Now`), Transfers & Reconciliation, Dashboard, Transactions/Receipts/CSV, Webhooks, and env-gated Sandbox Simulation.
- **Core Services (`app/services/`):** Vendor-independent `LedgerService` (double-entry, `BIGINT` kobo), `SplitMath` + `SplitEngine`, `TransferService`, `PayInService`, `KycService`, `WalletService`, `BeneficiaryService`, `StatementService`, and `AuditService`.
- **Provider Ports & Adapters (`app/ports/`, `app/adapters/`):**
  - `PaymentProvider` -> `HePaidAdapter` (primary) / `PaystackAdapter` (documented Nigerian fallback)
  - `VerificationProvider` -> `RegionKycRouter` -> `DojahAdapter` (`NG`: BVN or NIN + liveness)
  - `EmailProvider` -> `ResendAdapter`
- **Safety-Net Worker (`app/workers/scheduler.py`):** Recovers confirmed unsplit credits and reconciles stale pending transfers.

## Local Setup

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
pip install --default-timeout=60 -r requirements.txt
cp .env.example .env
```

Update `.env` with your PostgreSQL `DATABASE_URL`, `JWT_SECRET_KEY`, and sandbox credentials (`HEPAID_SECRET_KEY` or `PAYMENT_PROVIDER=paystack` + `PAYSTACK_SECRET_KEY`, `DOJAH_*`, `RESEND_API_KEY`).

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

### Quick `curl` Smoke Flow

```bash
# 1. Health check
curl http://127.0.0.1:8000/health

# 2. Register & login
curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"first_name":"Ada","last_name":"Lovelace","email":"ada@example.com","password":"Password123!","confirm_password":"Password123!"}'

# 3. Run live payment sandbox smoke test
python -m scripts.smoke_payment
```

## Run Tests

```bash
pytest -q --tb=short
```

## Deploy to Render (Free Tier)

This repo includes [render.yaml](render.yaml) (FastAPI web service + free PostgreSQL database). Connect your repository in the Render Dashboard as a **Blueprint**, fill in the secret environment variables (`sync: false`), and Render will run `pip install -r requirements.txt && alembic upgrade head` automatically.
