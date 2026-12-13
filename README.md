# PaySplit Backend

PaySplit automatically splits a salary. Each user gets a dedicated **collection account**. When salary lands there, the user's **split rules** send fixed amounts or percentages to internal savings **wallets** or to external **beneficiaries** (bank transfers). Every kobo is recorded in a double-entry ledger, payouts are safe to retry, and statuses are reconciled with the provider.

This repo is the **API only**; web and mobile apps consume it. It was built for the Talent Nation Backend Engineer assessment, with correctness and security first.

| | |
|---|---|
| **Live API** | https://paysplit-backend-viej.onrender.com |
| **Swagger UI** | https://paysplit-backend-viej.onrender.com/docs |
| **Demo video** | [Watch on Google Drive](https://drive.google.com/file/d/1kUjKpjVlURh7o2vr4Xb9Emq4i7bB_C3H/view?usp=drive_link) |
| **OpenAPI / Postman** | [docs/openapi.json](docs/openapi.json) · [docs/postman_collection.json](docs/postman_collection.json) (54 requests, live URL preset) |
| **Tool-choice writeup / demo script** | [docs/tool_choice_writeup.md](docs/tool_choice_writeup.md) · [docs/demo-script.md](docs/demo-script.md) |

> Render's free tier sleeps when idle. The first request after a pause can take up to a minute.

## Features

- **Auth:** register, email verification, JWT access tokens with rotating refresh tokens, password reset.
- **KYC:** BVN/NIN through Dojah's sandbox plus liveness. Money can't move until KYC is approved, and tiered limits apply.
- **Accounts and destinations:** a collection account from the payment provider, savings wallets, and beneficiaries whose bank names are checked with the provider.
- **Split rules:** fixed or percentage, priority 1–10, preview before saving, automatic split on pay-in, and a manual "run now".
- **Payouts:** idempotent transfers, signed webhooks, reconciliation, and safe retry.
- **Scheduler:** recovers missed splits and reconciles stale transfers; it never double-runs.
- **History:** dashboard, transactions, receipts, CSV statement, in-app notifications, transactional emails, and a personal data export.

## How it works

```
Provider ──signed webhook──► verify signature ─► store event (dedupe) ─► incoming credit (dedupe)
        ─► ledger: salary_payin ─► SplitEngine (locked, one run per credit)
              wallet rule      → ledger move (instant)
              beneficiary rule → reserve in ledger → provider transfer (idempotency key)
              not enough funds → rule skipped, requested vs available recorded
        ─► remainder stays in the collection account ─► notification + email
```

The code is layered: **routers** (`app/api/v1`), then **services** (business logic), then **ports** (interfaces), then **adapters** (Paystack, HePaid, Dojah, SMTP, Resend). The core never imports a provider, so switching provider is a configuration change.

**Money rules**
- All amounts are integer **kobo**; there are no floats. Percentages are stored in basis points.
- The double-entry ledger is balanced on every posting. Balances are calculated from the entries, never stored.
- Ledger rows are immutable: an ORM guard and a PostgreSQL trigger both block changes. Corrections are new reversing entries.
- **Rule order:** priority ascending, then the earlier-created rule.
- **Percentages:** calculated on the original salary and rounded **down** to the kobo, so a split never exceeds the funds.
- **Insufficient funds:** the rule is skipped entirely and the split continues.
- **Over-allocation:** active percentages above 100% are rejected, and only one rule is allowed per destination.

**Never paying twice or splitting twice:**
- unique webhook event ids;
- unique provider transaction references;
- a unique split per credit;
- unique transfer idempotency keys;
- row locks;
- a scheduler advisory lock.

A retry always asks the provider for the real status first.

More detail: [architecture](docs/architecture.md) · [database and ledger](docs/database.md) · [providers](docs/providers.md) · [decisions](docs/decisions.md).

## API overview

All routes are under `/api/v1`. Full schemas are in `/docs`.

| Area | Endpoints | Access |
|---|---|---|
| Auth | `auth/register`, `verify-email`, `resend-verification`, `login`, `refresh`, `forgot-password`, `reset-password`, `me` | public / token |
| Profile & KYC | `profile` (GET/PATCH), `profile/export`, `kyc/start`, `kyc/status` | verified email |
| Collection account | `salary-account`, `salary-account/provision`, `salary-account/expected-date` | verified; provision needs KYC |
| Wallets | `wallets` CRUD, `wallets/{id}/move-to-salary` | verified; move needs KYC |
| Beneficiaries | `beneficiaries` CRUD | verified |
| Split rules | `split-rules` CRUD, `preview`, `activate`, `pause` | verified; activate needs KYC |
| Splits & transfers | `splits`, `splits/run-now`, `transfers`, `transfers/{id}/reconcile`, `transfers/{id}/retry` | verified; actions need KYC |
| Reporting | `dashboard`, `transactions`, `transactions/{id}/receipt`, `statements/export.csv`, `notifications` | verified |
| Webhooks | `webhooks/payments/{provider}`, `webhooks/kyc/dojah` | provider signature |
| Internal | `internal/scheduler/run` | `X-Scheduler-Token` header |

Errors use `{"detail": "..."}`. Status codes: 401 for a bad token or signature, 403 when email or KYC isn't verified, 404 when a resource is missing or belongs to someone else, 422 for invalid input, 429 when rate-limited, and 502 for a provider error.

## Security

- Every protected route checks the token, and every lookup is filtered by owner.
- All input is validated with Pydantic.
- Auth and money endpoints are rate-limited per IP.
- Passwords are hashed with scrypt; tokens are stored hashed.
- BVN/NIN is stored only masked and hashed; logs redact secrets and IDs.
- An audit log records logins, KYC, rule changes, transfers and exports.
- Secrets live only in environment variables.
- In production the app refuses to start without a valid `DATABASE_URL` and a strong `JWT_SECRET_KEY`.

## Providers (sandbox / test mode only)

| Need | Provider | Status |
|---|---|---|
| Payments | **Paystack** (live) | Key and signed webhooks work. Dedicated accounts are pending: Paystack must enable "Dedicated NUBAN" for the account |
| Payments (alternative) | HePaid | Adapter done and virtual account verified. Not used live because the webhook secret was unavailable |
| KYC | Dojah sandbox | BVN/NIN verified |
| Email | ZeptoMail SMTP | Real delivery verified (Resend also supported) |
| Hosting | Render web service + PostgreSQL | Live |

## Run locally

Requires Python 3.12 and PostgreSQL 14+.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1              # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env                    # then edit .env
alembic upgrade head
uvicorn app.main:app --reload             # open http://127.0.0.1:8000/docs
```

Key settings in `.env` (the full list with defaults is in [.env.example](.env.example)):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL URL; required |
| `JWT_SECRET_KEY` | Random value, 32+ characters; required |
| `PAYMENT_PROVIDER`, `PAYSTACK_SECRET_KEY` | Payments (`paystack` or `hepaid`) |
| `DOJAH_APP_ID`, `DOJAH_SECRET_KEY` | KYC |
| `EMAIL_PROVIDER=smtp`, `SMTP_HOST/PORT/USERNAME/PASSWORD/FROM` | Email |
| `SCHEDULER_INTERVAL_SECONDS`, `SCHEDULER_TOKEN` | Scheduler loop and cron trigger |

Missing provider keys don't stop the app; that feature returns a clear error instead.

## Tests

```bash
pytest -q --tb=short                                   # 73 tests, SQLite, no network
TEST_DATABASE_URL=postgresql://... pytest -q           # same suite on a throwaway PostgreSQL DB
```

The suite covers split math and rounding, the ledger, idempotency, webhooks, retry and reconciliation, the scheduler, auth and permissions, KYC gating, adapters, migrations, and checks that the docs match the API. See [docs/testing.md](docs/testing.md).

## Deploy (Render)

[render.yaml](render.yaml) defines a free web service and a PostgreSQL database.

- **Python:** 3.12.10, pinned via `.python-version`.
- **Start command:** `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- **Health check:** `/health`.

Set the variables above in Render's **Environment**, using the database's Internal URL. Then point Paystack's **Test Webhook URL** at `https://<service>.onrender.com/api/v1/webhooks/payments/paystack`. Step-by-step setup: [docs/manual-setup.md](docs/manual-setup.md).

## Known limitations

- Live collection accounts wait on Paystack enabling dedicated accounts. The sandboxes also have no API to simulate a deposit.
- Not built: monthly summary email, upcoming-split reminder, PDF statements (CSV exists), Sentry.
- Rate limiting is in memory, which is fine for a single instance.

Current status and next steps: [docs/progress.md](docs/progress.md).
