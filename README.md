# PaySplit Backend

API for automated salary splitting in Nigeria. A verified user gets a dedicated collection account. Each confirmed salary pay-in runs the user's split rules: money moves to internal savings **wallets** and external **beneficiaries**. Every movement is recorded in a double-entry ledger, payouts are idempotent, and statuses are reconciled with the payment provider.

| | |
|---|---|
| **Live API** | https://paysplit-backend-viej.onrender.com (Render free tier; first request after idle can take ~1 minute) |
| **Interactive docs** | https://paysplit-backend-viej.onrender.com/docs |
| **OpenAPI spec** | [docs/openapi.json](docs/openapi.json), also served at `/openapi.json` |
| **Postman collection** | [docs/postman_collection.json](docs/postman_collection.json): every endpoint, pointed at the live URL |
| **Tool-choice writeup** | [docs/tool_choice_writeup.md](docs/tool_choice_writeup.md) |
| **Demo script** | [docs/demo-script.md](docs/demo-script.md) |

## Architecture

```
app/api/v1/      FastAPI routers (thin: validation, auth, HTTP mapping)
app/services/    Vendor-independent core: ledger, split math + engine, transfers,
                 pay-in, KYC, wallets, beneficiaries, statements, notifications, audit
app/ports/       Provider interfaces: PaymentProvider, VerificationProvider, EmailProvider
app/adapters/    Paystack + HePaid (payments), Dojah (KYC, NG), SMTP + Resend (email)
app/workers/     Pay-cycle scheduler (backstop splits + transfer reconciliation)
alembic/         Migrations (0001 schema, 0002 notifications, 0003 ledger immutability)
```

The split engine, ledger and scheduler never import a provider. The configured adapter is chosen by `PAYMENT_PROVIDER` / `EMAIL_PROVIDER`, and KYC goes through a region router (`NG` → Dojah).

### Money rules
- Amounts are integer **kobo** (`BIGINT`). There are no floats, and the currency is always stored.
- **Double-entry ledger.** Every transaction balances (debits = credits). Balances are derived from entries, never stored. Ledger rows cannot be updated or deleted: an ORM guard and a PostgreSQL trigger both block it, so corrections are new reversing entries.
- **Split order.** Rules run in ascending `priority`; ties go to the earlier `created_at`, then the rule id.
- **Percentages** apply to the original salary and **round down** to the kobo, so a split never exceeds the funds.
- **Insufficient funds.** If a rule doesn't fit the funds remaining, it is skipped (requested and available amounts are recorded) and the next rule runs.
- **Remainder.** Any remainder stays in the collection account.
- **One split per pay-in.** This is enforced by a unique constraint on `split_executions.incoming_credit_id`, a row lock on the credit, and a PostgreSQL advisory lock for the scheduler.
- **Transfers.** Every transfer carries an idempotency key. A pending or uncertain transfer is reconciled with the provider before any retry, and webhook statuses never move backwards.

## How the assessment requirements are met

| Requirement | Where |
|---|---|
| Sign up, sign in, sessions, password reset | `/api/v1/auth/*` (JWT access + rotating refresh tokens, email verification) |
| Authorization on every protected endpoint | `get_current_user` / `get_verified_user` / `get_kyc_approved_user` dependencies; webhooks use signatures |
| KYC (NIN/BVN + liveness), disbursement blocked until verified | `/api/v1/kyc/*` via Dojah sandbox; money actions need `kyc_tier >= 1` |
| Tiered limits | `kyc_tier_limits`: tier 0 cannot disburse; tier 1 has per-transfer and daily limits |
| Collection account and pay-in triggering the split | `POST /api/v1/salary-account/provision`, signed `POST /api/v1/webhooks/payments/{provider}` |
| CRUD for wallets, beneficiaries, rules | `/api/v1/wallets`, `/api/v1/beneficiaries`, `/api/v1/split-rules` (+ `preview`, `activate`, `pause`) |
| Split on pay cycle and manually, never double-run | Webhook-triggered split, `POST /api/v1/splits/run-now`, scheduler (`/api/v1/internal/scheduler/run`) |
| Transfers safe to retry, provider callbacks handled | `/api/v1/transfers/{id}/retry` and `/reconcile`, webhook deduplication by event id |
| History, balances, receipts, statements | `/api/v1/dashboard`, `/api/v1/transactions`, `/transactions/{id}/receipt`, `/statements/export.csv` |
| Notifications and transactional email | `/api/v1/notifications`; emails for verification, KYC result, split summary, receipt, failed transfer |
| Audit log | `audit_logs` table: logins, rule changes, disbursements, KYC, data export |
| Reconciliation | Transfer reconcile endpoint + scheduler reconciles stale pending transfers |
| Rate limiting | Auth, KYC, run-now, retry, reconcile, export, scheduler trigger |
| PII and secrets | BVN/NIN stored masked and hashed; account numbers masked in exports and logs; secrets only in env vars |
| Data export | `GET /api/v1/profile/export` (JSON download, identifiers masked) |
| Health, structured logs | `/health` (database probe, 503 when down), JSON logs with secret scrubbing |

## Providers (all sandbox or test mode, no real money)

| Capability | Provider | Status, checked against the real sandboxes on 2026-12-12 |
|---|---|---|
| Payments | **Paystack** test mode (selected) | Key valid (bank list and balance 200). Signed webhooks verified on the live service. **Dedicated virtual accounts return "Dedicated NUBAN is not available for your business"** until Paystack enables the feature for the account, so salary-account provisioning fails until then. |
| Payments (alternative) | HePaid, behind the same port | Test-mode NGN virtual account creation verified. Not used live because the webhook signing secret could not be obtained from the console. |
| KYC | Dojah sandbox | BVN/NIN lookup verified (200). Liveness completes through Dojah's widget and webhook. |
| Email | ZeptoMail SMTP (`EMAIL_PROVIDER=smtp`) | Login and a real test send verified. Resend remains available. |

Honest limits: neither payment sandbox offers an API to simulate a deposit, so pay-ins come from the provider's dashboard or test bank. `POST /api/v1/sandbox/simulate-payin` is disabled in production and is not a deposit.

## Local setup

```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Windows PowerShell (source .venv/bin/activate on macOS/Linux)
python -m pip install -r requirements-dev.txt
copy .env.example .env                # then fill in your own sandbox values
alembic upgrade head
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs. Use test-mode keys only. `.env` is gitignored, so never commit it.

## Try it (live)

```bash
BASE=https://paysplit-backend-viej.onrender.com
curl $BASE/health
curl -X POST $BASE/api/v1/auth/register -H "Content-Type: application/json" \
  -d '{"first_name":"Ada","last_name":"Obi","email":"you@example.com","password":"Password123!","confirm_password":"Password123!"}'
# Paste the token from the verification email:
curl -X POST $BASE/api/v1/auth/verify-email -H "Content-Type: application/json" -d '{"token":"<token>"}'
curl -X POST $BASE/api/v1/auth/login -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"Password123!"}'
# Use the access_token as: -H "Authorization: Bearer <token>"
```

With Postman, import [docs/postman_collection.json](docs/postman_collection.json) and run **auth → Login** first. It saves the token, and the create requests save their ids for the next calls.

## Tests

```bash
pytest -q --tb=short                                   # SQLite, fast
TEST_DATABASE_URL=postgresql://user@localhost/paysplit_test pytest -q   # same tests on real PostgreSQL
python -m scripts.smoke_payment                         # optional: real sandbox checks for PAYMENT_PROVIDER
```

Tests cover the split math and engine, ledger balance and immutability, idempotent webhooks and transfers, retry-after-reconcile, the scheduler, auth and authorization, KYC gating, notifications, data export, SMTP, rate limiting, and config validation. They also check that `docs/openapi.json` and the Postman collection match the app. Regenerate them with `python -m scripts.export_openapi` and `python -m scripts.export_postman`.

## Deploy to Render (free tier)

[render.yaml](render.yaml) defines the web service and a free PostgreSQL database in Frankfurt.

| Setting | Value |
|---|---|
| Python | 3.12.10 (`.python-version`; otherwise Render picks 3.14) |
| Build command | `pip install -r requirements.txt` |
| Start command | `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |

Required to boot: `DATABASE_URL` (the database's **Internal Database URL**) and `JWT_SECRET_KEY` (random, 32+ characters). Each fails with a one-line error naming it. Everything else is optional at boot; a feature whose key is missing returns a clear error.

| Variable | Purpose |
|---|---|
| `APP_ENV=production` | Production mode (disables the sandbox simulation route) |
| `PAYMENT_PROVIDER=paystack`, `PAYSTACK_SECRET_KEY` | Payments (test key `sk_test_…`) |
| `DOJAH_APP_ID`, `DOJAH_SECRET_KEY`, `DOJAH_WEBHOOK_SECRET` (optional) | KYC |
| `EMAIL_PROVIDER=smtp`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | Email |
| `SCHEDULER_INTERVAL_SECONDS=300`, `SCHEDULER_TOKEN` | Pay-cycle scheduler |

**Webhooks.**
- **Paystack:** in the dashboard (Test mode), go to **Settings → API Keys & Webhooks** and set the Test Webhook URL to `https://paysplit-backend-viej.onrender.com/api/v1/webhooks/payments/paystack`. Paystack signs with the secret key, so no extra secret is needed.
- **Dojah:** point its webhook at `/api/v1/webhooks/kyc/dojah`.
- Signatures are verified over the raw request body.

**Scheduler.** Render's free instance sleeps when idle, which pauses the in-process loop. To cover that, point a free cron service (for example cron-job.org) at `POST /api/v1/internal/scheduler/run` with the header `X-Scheduler-Token: <SCHEDULER_TOKEN>`.
