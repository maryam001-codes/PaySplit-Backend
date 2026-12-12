# PaySplit Backend

PaySplit automatically splits a person's salary. The user gets a dedicated **collection account**. When salary lands in it, PaySplit runs the user's **split rules**. Each rule sends a fixed amount or a percentage either to an internal savings **wallet** or to an external **beneficiary** (a bank transfer). Every kobo is recorded in a double-entry ledger, payouts are safe to retry, and statuses are reconciled with the payment provider.

This repository is the **API and core engine only**. Separate web and mobile apps consume it. It was built for the Talent Nation Backend Engineer assessment (3-day timebox), with correctness and security put ahead of breadth.

| | |
|---|---|
| **Live API** | https://paysplit-backend-viej.onrender.com |
| **Interactive docs (Swagger UI)** | https://paysplit-backend-viej.onrender.com/docs |
| **OpenAPI spec** | [docs/openapi.json](docs/openapi.json), also served live at `/openapi.json` |
| **Postman collection** | [docs/postman_collection.json](docs/postman_collection.json): all 54 operations, pointed at the live URL |
| **Tool-choice writeup** | [docs/tool_choice_writeup.md](docs/tool_choice_writeup.md) |
| **Demo script** | [docs/demo-script.md](docs/demo-script.md) |

> The live service runs on Render's free tier. After about 15 idle minutes it goes to sleep, and the next request can take up to a minute while it wakes.

---

## Contents

1. [What it does](#1-what-it-does)
2. [Architecture](#2-architecture)
3. [How money moves](#3-how-money-moves)
4. [Split rules in detail](#4-split-rules-in-detail)
5. [Identity verification (KYC) and limits](#5-identity-verification-kyc-and-limits)
6. [Authentication and sessions](#6-authentication-and-sessions)
7. [Webhooks, idempotency and reconciliation](#7-webhooks-idempotency-and-reconciliation)
8. [Pay-cycle scheduler](#8-pay-cycle-scheduler)
9. [Notifications and emails](#9-notifications-and-emails)
10. [Security](#10-security)
11. [API reference](#11-api-reference)
12. [Third-party providers](#12-third-party-providers)
13. [Run it locally](#13-run-it-locally)
14. [Configuration (environment variables)](#14-configuration-environment-variables)
15. [Tests](#15-tests)
16. [Deploy to Render](#16-deploy-to-render)
17. [Assessment requirements checklist](#17-assessment-requirements-checklist)
18. [Known limitations](#18-known-limitations)
19. [Troubleshooting](#19-troubleshooting)
20. [Project structure and further docs](#20-project-structure-and-further-docs)

---

## 1. What it does

A typical user journey:

1. **Sign up and verify email.** The user registers, receives a verification token by email, and confirms it.
2. **Verify identity (KYC).** The user submits a BVN or NIN. Dojah's sandbox checks it, and a liveness check completes approval. Until KYC is approved, no money can move.
3. **Get a collection account.** PaySplit asks the payment provider for a dedicated bank account number. The salary is paid into it.
4. **Set up destinations.** Savings wallets (internal) and beneficiaries (external bank accounts, whose names are checked with the provider).
5. **Write rules.** For example "10% to Tithe wallet", "₦100,000 to Mum", "₦50,000 to Brother", "₦200,000 to Savings".
6. **Salary arrives.** The provider sends a signed webhook. PaySplit records the credit and runs the split. Wallet shares move inside the ledger; beneficiary shares become bank transfers.
7. **Track everything.** Dashboard, transaction history, per-transaction receipts, CSV statements, in-app notifications, emails, and a full data export.

Worked example from the brief: a salary of ₦600,000 (60,000,000 kobo):

| Priority | Rule | Calculation | Amount |
|---|---|---|---|
| 1 | Tithe wallet, 10% | 10% of 60,000,000 | 6,000,000 kobo (₦60,000) |
| 2 | Mum, fixed | | 10,000,000 kobo (₦100,000) |
| 3 | Brother, fixed | | 5,000,000 kobo (₦50,000) |
| 4 | Savings wallet, fixed | | 20,000,000 kobo (₦200,000) |
| | **Remainder** (stays in collection account) | 60,000,000 − 41,000,000 | 19,000,000 kobo (₦190,000) |

If the salary were only ₦300,000, the first three rules would use ₦180,000. Rule 4 would then ask for ₦200,000 with only ₦120,000 left, so it is **skipped**: requested and available amounts are recorded, and ₦120,000 stays in the collection account.

---

## 2. Architecture

```
            Web / mobile clients                     Payment provider, Dojah, SMTP
                    │  HTTPS + JWT                            ▲   │ signed webhooks
                    ▼                                         │   ▼
┌───────────────────────────────────────────────────────────────────────────────┐
│ app/api/v1/        FastAPI routers: validation, auth dependencies, rate limits │
├───────────────────────────────────────────────────────────────────────────────┤
│ app/services/      Core logic (no provider imports)                            │
│   SplitMath ─ SplitEngine ─ LedgerService ─ TransferService ─ PayInService     │
│   KycService ─ AccountService ─ Wallet/Beneficiary/Rule services               │
│   StatementService ─ NotificationService ─ AuditService ─ DataExportService    │
├───────────────────────────────────────────────────────────────────────────────┤
│ app/ports/         Interfaces: PaymentProvider, VerificationProvider, Email    │
│ app/adapters/      Paystack, HePaid │ Dojah (+ region router) │ SMTP, Resend    │
├───────────────────────────────────────────────────────────────────────────────┤
│ app/workers/       Pay-cycle scheduler (backstop splits + reconciliation)      │
│ app/models/ + alembic/   SQLAlchemy models, migrations 0001–0003               │
└───────────────────────────────────────────────────────────────────────────────┘
                                   PostgreSQL
```

**Design principles**
- **Provider-agnostic core.** The split engine, ledger and scheduler only talk to the port interfaces in `app/ports/`. The adapter is chosen by configuration (`PAYMENT_PROVIDER`, `EMAIL_PROVIDER`). KYC goes through a region router (`NG` → Dojah), so another country only needs another adapter.
- **Normalized models.** Every provider response maps to one internal record and one status set: KYC is `not_started` … `approved`/`rejected`; transfers are `pending`/`retrying`/`success`/`failed`.
- **Thin routers.** Routers validate input, check authorization and translate errors. Business rules live in services.
- **The database enforces the rules that matter**: unique constraints, check constraints, row locks, an advisory lock and an immutability trigger. It doesn't rely only on application checks.

More detail: [docs/architecture.md](docs/architecture.md) and [docs/database.md](docs/database.md).

---

## 3. How money moves

### Representation
- Every amount is an integer number of **kobo** (`BIGINT`; 100 kobo = ₦1). There are no floats anywhere in money code. The currency (`NGN`) is stored on every ledger entry and transfer.
- Percentages are **basis points** (`percentage_bps`, 1–10,000 where 10,000 = 100%).

### Double-entry ledger
Every movement is one `ledger_transaction` with two or more `ledger_entries`. Debits always equal credits, and `LedgerService` refuses unbalanced or non-positive postings. An account's balance is **derived** from its entries (credits − debits). It is never stored or edited.

| Flow | Ledger transaction type | Debit | Credit |
|---|---|---|---|
| Salary arrives | `salary_payin` | system pay-in clearing | user collection account |
| Wallet share | `wallet_allocation` | user collection account | user wallet |
| Beneficiary share, reserved before sending | `payout_reserve` | user collection account | system payout clearing |
| Transfer confirmed by provider | `payout_settle` | system payout clearing | system external settled |
| Transfer failed or reversed | `payout_reversal` | system payout clearing | user collection account (money returned) |
| User moves savings back | `wallet_to_salary` | user wallet | user collection account |

**Immutability.** Posted entries and transactions can't be updated or deleted. An ORM guard (`LedgerImmutableError`) and a PostgreSQL trigger (migration 0003) both reject it. A correction is always a new, reversing transaction. Each ledger transaction also has a unique `idempotency_key`, so reposting the same event is a no-op.

### End-to-end pay-in → split → payout

```
Provider ──(signed webhook)──► /api/v1/webhooks/payments/{provider}
  1. verify signature over the raw body          (reject: 401)
  2. store event by (provider, event_id)         (duplicate: "already_processed")
  3. incoming_credit unique (provider, tx_ref)   (same deposit twice: "already_credited")
  4. ledger: salary_payin → collection account
  5. SplitEngine.execute_for_credit
       lock credit row + collection account (SELECT … FOR UPDATE)
       one split_execution per credit (unique index)
       for each active rule, by priority:
          wallet       → wallet_allocation (instant)
          beneficiary  → tier-limit check → payout_reserve → provider transfer
                         (idempotency key) → settle / reverse on result or webhook
          not enough   → item "skipped_insufficient_funds" (requested vs available)
       remainder stays in the collection account
  6. notification + email summary
```

---

## 4. Split rules in detail

| Field | Meaning |
|---|---|
| `destination_type` | `wallet` or `beneficiary`. Exactly one of `wallet_id` / `beneficiary_id` is set (database check constraint) |
| `allocation_method` | `fixed` (needs `amount_kobo` > 0) or `percentage` (needs `percentage_bps` 1–10,000) |
| `priority` | 1–10. Lower runs first |
| `status` | `draft` → `active` ↔ `paused` |

**Validation**
- **One rule per destination.** A wallet or beneficiary can have only one live rule, enforced by partial unique indexes.
- **No over-allocation.** Active percentage rules can't total more than 100%. Over-allocated rule sets are rejected with a clear message.
- **KYC to activate.** Draft rules can be created after email verification, but activating one requires approved KYC.
- **Destination ownership.** The destination must belong to the same user, or the API returns 404.

**Execution semantics (deterministic)**
- **Order.** Rules run in ascending `priority`. Ties go to the earlier `created_at`, then the rule id.
- **Percentages.** They are calculated on the **original confirmed salary amount**, not on what's left.
- **Rounding.** Rounding is **down to the kobo** (`amount × bps // 10000`). A rule never gets more than its exact share, and the sum can never exceed the funds. Leftover kobo from rounding stays in the remainder.
- **Insufficient funds.** If a rule's amount is more than what remains, the rule is **skipped entirely** (no partial payment). The item records `requested_amount_kobo` and `available_amount_kobo`, and execution continues with the next rule.
- **Tier limits.** A beneficiary payout above the user's per-transfer or daily limit is skipped as `skipped_limit_exceeded`.
- **Remainder.** It stays in the collection account. The user can run the split again later (`POST /splits/run-now`) or leave it.
- **Execution status.** `successful` (everything allocated), `partially_completed` (something skipped or failed), or `failed`.
- **Preview.** `POST /split-rules/preview` with `salary_amount_kobo` runs the same math without moving money.

Snapshots (`priority_snapshot`, `allocation_method_snapshot`) are stored on each execution item, so history stays correct even if the rule is later edited.

---

## 5. Identity verification (KYC) and limits

1. `PATCH /api/v1/profile` sets `country` (`NG`) and phone number.
2. `POST /api/v1/kyc/start` with `{"id_type": "bvn" | "nin", "id_number": "<11 digits>"}`. The region router sends it to Dojah. The ID is stored only **masked** (`*******2222`) and **hashed**; the raw number is never stored or logged.
3. Dojah's liveness check completes through its widget. The result arrives at `POST /api/v1/webhooks/kyc/dojah` (HMAC-SHA256 `x-dojah-signature`). Approval upgrades the user to tier 1.
4. `GET /api/v1/kyc/status` shows the status, masked ID, liveness status and next step.

**Tiered limits** (`kyc_tier_limits` table, seeded by migration 0001):

| Tier | Who | Collection account | Disbursement | Per transfer | Per day |
|---|---|---|---|---|---|
| 0 | Unverified | No | No | ₦0 | ₦0 |
| 1 | BVN/NIN + liveness approved | Yes | Yes | ₦1,000,000 | ₦5,000,000 |

Money-moving endpoints (provision account, run split, retry or reconcile transfer, move wallet to salary) need tier ≥ 1. Otherwise they return `403 KYC approval is required…`.

---

## 6. Authentication and sessions

| Step | Endpoint | Notes |
|---|---|---|
| Register | `POST /auth/register` | Password ≥ 8 characters with confirmation; a duplicate email returns 409; a verification email is sent |
| Verify email | `POST /auth/verify-email` | Single-use token, valid 24 h; `resend-verification` issues a new one |
| Log in | `POST /auth/login` | Returns a short-lived **JWT access token** (30 min) and an opaque **refresh token** (7 days) |
| Refresh | `POST /auth/refresh` | **Rotates**: the old refresh token is marked used and can't be replayed |
| Forgot / reset password | `POST /auth/forgot-password`, `/auth/reset-password` | The same response whether or not the email exists, so accounts can't be discovered. The reset token is valid 1 h |
| Who am I | `GET /auth/me` | |

Send the access token as `Authorization: Bearer <token>`. Three dependency levels protect routes:
- `get_current_user`: any valid token.
- `get_verified_user`: email verified. Most read and CRUD routes.
- `get_kyc_approved_user`: KYC tier ≥ 1. Money-moving routes.

Opaque tokens (verification, reset, refresh) are stored **hashed**. Passwords are hashed with **scrypt** and a random per-user salt. Logins and failed logins are audit-logged, and each login creates a "new sign-in" security notification.

---

## 7. Webhooks, idempotency and reconciliation

**Webhook endpoints**
- `POST /api/v1/webhooks/payments/{provider}` (`paystack` or `hepaid`, which must match `PAYMENT_PROVIDER`).
- `POST /api/v1/webhooks/kyc/dojah`.

| Guarantee | How |
|---|---|
| Authentic | Signature checked over the **raw request body** before parsing: Paystack HMAC-SHA512 (`x-paystack-signature`, secret key); HePaid `HePaid-Signature: t=…,v1=…` (HMAC-SHA256 over `"{t}." + body`, `whsec_` secret, 5-minute replay window); Dojah HMAC-SHA256. Invalid → 401 |
| Duplicates harmless | `webhook_events` unique on `(provider, event_id)`; `incoming_credits` unique on `(provider, provider_tx_ref)` |
| Out-of-order safe | Transfer status changes are monotonic: a final `success`/`failed` is never moved backwards |
| No double payment | Each transfer has a unique `idempotency_key` sent to the provider. A retry **reconciles with the provider first** and only re-sends if the provider confirms the first attempt failed |
| Failure accounting | A failed or reversed transfer posts `payout_reversal`, returning the money to the collection account, and notifies the user |

**Reconciliation.** `POST /api/v1/transfers/{id}/reconcile` asks the provider for the true status and applies it. The scheduler reconciles every `pending`/`retrying` transfer older than 5 minutes. Differences are written to the audit log and the transfer record.

---

## 8. Pay-cycle scheduler

Splits are **event-driven**: the moment a pay-in webhook is confirmed, the split runs. The scheduler is the reliability backstop for each pay cycle:

1. It finds **confirmed credits that were never split** (for example after a crash or a missed run) and splits them.
2. It **reconciles stale transfers** with the provider.

It runs two ways:
- **In-process loop** every `SCHEDULER_INTERVAL_SECONDS` (300 on Render; 0 disables it).
- **External trigger** `POST /api/v1/internal/scheduler/run` with the header `X-Scheduler-Token: <SCHEDULER_TOKEN>`. Use a free cron service, because Render's free instance sleeps when idle. Without a configured token the route returns 404; with a wrong token, 401.

**It never double-runs.** A PostgreSQL **advisory lock** allows one scheduler pass at a time across instances. The credit row is locked during a split, and a **unique index** on `split_executions.incoming_credit_id` makes a second split for the same credit impossible.

The user's expected salary day can be stored (`PUT /salary-account/expected-date`, day 1–31). It is shown on the dashboard.

---

## 9. Notifications and emails

| Event | In-app notification (`/api/v1/notifications`) | Email |
|---|---|---|
| Registration | | Verification token |
| Password reset requested | | Reset token |
| New sign-in | `security.login` | |
| KYC approved or rejected | `kyc.approved` / `kyc.rejected` | Result email |
| Split executed (full or partial, with skipped count) | `split.executed` | Split summary |
| Transfer to a beneficiary | | Receipt |
| Transfer failed | `transfer.failed` | Failure alert |

Notifications support pagination, `unread_only`, mark one as read, and mark all as read. Creating a notification never undoes a money movement: failures are logged and ignored. Email goes through ZeptoMail SMTP (`EMAIL_PROVIDER=smtp`) or Resend.

---

## 10. Security

- **Authorization on every protected route** (see §6). Every resource is looked up by id **and** owner, so another user's id returns 404, never their data.
- **Input validation.** All bodies are Pydantic models: lengths, 11-digit BVN/NIN, enums, positive amounts, priority range. Invalid input returns 422 with field details.
- **Rate limiting** (per client IP, sliding window):

  | Endpoint | Limit |
  |---|---|
  | register, login | 10 / minute |
  | resend-verification, forgot-password, kyc/start, profile/export | 5 / minute |
  | splits/run-now, transfers/{id}/retry | 5 / minute |
  | transfers/{id}/reconcile | 10 / minute |
  | internal/scheduler/run | 6 / minute |

  The client IP is the **last** `X-Forwarded-For` entry, the one added by Render's proxy. Earlier entries are client-controlled and could be forged to dodge the limit.
- **Secrets.** Only in environment variables. `.env` is gitignored, and `.env.example` has placeholders only. Structured JSON logs scrub known secret fields.
- **PII.**
  - BVN/NIN are stored masked and hashed.
  - Bank account numbers are masked in exports.
  - Email-provider errors never echo server replies.
  - At provisioning, a BVN/NIN is accepted only if it matches the KYC hash. It is forwarded once and not stored.
- **Audit log** (`audit_logs`). Who did what, when and from which IP, for:
  - registration, logins and failed logins, verification, password reset
  - profile changes, KYC start and result
  - rule create, update, activate, pause and delete
  - wallet and beneficiary changes
  - collection account provisioning, pay-in confirmation, split execution
  - transfer retry and reconcile, data export
- **Data export.** `GET /api/v1/profile/export` gives the user a JSON copy of their data with identifiers masked.
- **Production safety.** The sandbox simulation route is disabled in production. Startup fails fast with a one-line message if `DATABASE_URL` or `JWT_SECRET_KEY` is missing or weak.

---

## 11. API reference

Base URL: `https://paysplit-backend-viej.onrender.com` (or `http://127.0.0.1:8000` locally). Full schemas, examples and "Try it out" are on `/docs`.

Auth column: **public**; **token** = any logged-in user; **verified** = email verified; **KYC** = KYC tier ≥ 1; **signature** = provider signature; **cron token** = `X-Scheduler-Token`.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/` | public | Service name and links |
| GET | `/health` | public | Liveness + database probe (503 if the DB is down) |
| POST | `/api/v1/auth/register` | public | Create an account, send verification email |
| POST | `/api/v1/auth/verify-email` | public | Confirm email with token |
| POST | `/api/v1/auth/resend-verification` | public | New verification token |
| POST | `/api/v1/auth/login` | public | Access + refresh tokens |
| POST | `/api/v1/auth/refresh` | public | Rotate refresh token, new access token |
| POST | `/api/v1/auth/forgot-password` | public | Email a reset token |
| POST | `/api/v1/auth/reset-password` | public | Set a new password |
| GET | `/api/v1/auth/me` | token | Current user summary |
| GET / PATCH | `/api/v1/profile` | verified | View / update profile (country, phone) |
| GET | `/api/v1/profile/export` | verified | Download all personal data (JSON) |
| POST | `/api/v1/kyc/start` | verified | Submit BVN/NIN |
| GET | `/api/v1/kyc/status` | verified | KYC status and next step |
| GET | `/api/v1/dashboard` | verified | Balances, recent activity, KYC status, next expected salary |
| POST | `/api/v1/salary-account/provision` | KYC | Create the collection account |
| GET | `/api/v1/salary-account` | verified | Collection account details |
| PUT | `/api/v1/salary-account/expected-date` | verified | Expected salary day (1–31) |
| GET / POST | `/api/v1/wallets` | verified | List / create wallets |
| GET / PATCH / DELETE | `/api/v1/wallets/{wallet_id}` | verified | Wallet detail (with balance) / update / soft delete |
| POST | `/api/v1/wallets/{wallet_id}/move-to-salary` | KYC | Move savings back to the collection account |
| GET / POST | `/api/v1/beneficiaries` | verified | List / create (bank name checked with provider) |
| GET / PATCH / DELETE | `/api/v1/beneficiaries/{beneficiary_id}` | verified | Detail / update / soft delete |
| GET / POST | `/api/v1/split-rules` | verified | List / create rules |
| POST | `/api/v1/split-rules/preview` | verified | Simulate a split for a salary amount |
| GET / PATCH / DELETE | `/api/v1/split-rules/{rule_id}` | verified | Detail / update / delete |
| POST | `/api/v1/split-rules/{rule_id}/activate` | verified (+KYC) | Activate a rule |
| POST | `/api/v1/split-rules/{rule_id}/pause` | verified | Pause a rule |
| GET | `/api/v1/splits` | verified | Split execution history |
| GET | `/api/v1/splits/{split_id}` | verified | Execution with per-rule items |
| POST | `/api/v1/splits/run-now` | KYC | Manual split of the current collection balance |
| GET | `/api/v1/transfers` | verified | Outbound transfers |
| GET | `/api/v1/transfers/{transfer_id}` | verified | Transfer detail |
| POST | `/api/v1/transfers/{transfer_id}/reconcile` | KYC | Sync status with provider |
| POST | `/api/v1/transfers/{transfer_id}/retry` | KYC | Retry safely (reconciles first) |
| GET | `/api/v1/transactions` | verified | Paginated, filterable history (type, search, dates) |
| GET | `/api/v1/transactions/{tx_id}/receipt` | verified | Receipt for one transaction |
| GET | `/api/v1/statements/export.csv` | verified | CSV statement |
| GET | `/api/v1/notifications` | verified | In-app notifications (`unread_only`, `limit`, `offset`) |
| POST | `/api/v1/notifications/{notification_id}/read` | verified | Mark one read |
| POST | `/api/v1/notifications/read-all` | verified | Mark all read |
| POST | `/api/v1/webhooks/payments/{provider}` | signature | Pay-in and transfer events |
| POST | `/api/v1/webhooks/kyc/dojah` | signature | KYC results |
| POST | `/api/v1/internal/scheduler/run` | cron token | One scheduler pass |
| POST | `/api/v1/sandbox/simulate-payin` | KYC | Local development only; 403 in production |

**Errors** use FastAPI's standard shape: `{"detail": "Human-readable message"}`. Validation errors (422) return a list of `{loc, msg, type}`.

| Code | Meaning |
|---|---|
| 400 | Business rule broken (for example over-allocation, mismatched BVN) |
| 401 | Missing or invalid token / webhook signature |
| 403 | Email not verified or KYC not approved |
| 404 | Not found, or not yours |
| 409 | Conflict (for example duplicate email) |
| 422 | Invalid input |
| 429 | Rate limit |
| 502 | Payment or KYC provider error, with its message |
| 503 | Database unavailable (health check) |

**Postman:** import [docs/postman_collection.json](docs/postman_collection.json). It is grouped by area, and `baseUrl` is preset to the live service. Run **auth → Login** first: it saves `accessToken`, and the create requests save `walletId`, `beneficiaryId`, `ruleId` and so on for the next calls.

---

## 12. Third-party providers

All providers are free sandboxes or test modes, and no real money moves. Each one sits behind a port, so swapping is a configuration change.

| Capability | Provider | Status, checked against the real services on 2026-12-12 |
|---|---|---|
| Payments | **Paystack** test mode (live) | Test key valid (bank list and balance return 200). The live service verifies Paystack-signed webhooks. **Dedicated virtual accounts return "Dedicated NUBAN is not available for your business"** until Paystack enables the feature for the account. Until then, `POST /salary-account/provision` returns 502 with that message. |
| Payments (alternative) | HePaid (the brief's gateway) | Adapter complete. Test-mode NGN virtual-account creation verified (Active, gateway Monnify). Not used live: the webhook signing secret (`whsec_`) could not be obtained from the HePaid console, and without it pay-ins can't be verified. |
| KYC | Dojah sandbox | BVN/NIN lookup verified. Liveness through Dojah's widget and webhook. |
| Email | ZeptoMail SMTP (live) | Login and a real delivered test email verified. Resend is available as an alternative. |
| Hosting + database | Render free web service + PostgreSQL (Frankfurt) | Live; migrations run on every start. |

Full notes with documentation links: [docs/providers.md](docs/providers.md). Reasons for each choice: [docs/tool_choice_writeup.md](docs/tool_choice_writeup.md).

---

## 13. Run it locally

**Prerequisites:** Python 3.12, PostgreSQL 14+ (tested on 19), Git.

```powershell
git clone https://github.com/maryam001-codes/PaySplit-Backend.git
cd PaySplit-Backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1                      # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt
copy .env.example .env                            # macOS/Linux: cp .env.example .env
```

**Create the database** (psql asks for your PostgreSQL password privately):

```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -c "CREATE DATABASE paysplit;"
```

**Edit `.env`**. At minimum set:
- `DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/paysplit`. URL-encode special characters in the password: `@` → `%40`, `#` → `%23`, `/` → `%2F`.
- `JWT_SECRET_KEY` = any random string of 32 or more characters. You can generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- Provider keys (test mode) as needed; see §14.

**Migrate and run:**

```powershell
alembic upgrade head
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs.

**Quick curl flow** (works the same against the live URL):

```bash
BASE=http://127.0.0.1:8000
curl $BASE/health
curl -X POST $BASE/api/v1/auth/register -H "Content-Type: application/json" \
  -d '{"first_name":"Ada","last_name":"Obi","email":"you@example.com","password":"Password123!","confirm_password":"Password123!"}'
curl -X POST $BASE/api/v1/auth/verify-email -H "Content-Type: application/json" -d '{"token":"<token from email>"}'
TOKEN=$(curl -s -X POST $BASE/api/v1/auth/login -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"Password123!"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -X POST $BASE/api/v1/wallets -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Savings","category":"savings"}'
curl -X POST $BASE/api/v1/split-rules/preview -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"salary_amount_kobo":60000000}'
```

**Helper scripts**

| Command | What it does |
|---|---|
| `python -m scripts.smoke_payment` | Real sandbox checks for the configured payment provider (creates test records only) |
| `python -m scripts.export_openapi` | Regenerate `docs/openapi.json` |
| `python -m scripts.export_postman` | Regenerate `docs/postman_collection.json` from the OpenAPI schema |

---

## 14. Configuration (environment variables)

Settings load from the environment, then `.env`. Surrounding spaces are stripped. Only the first two are required to boot; a feature whose key is missing returns a clear error instead of crashing the app.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | **yes (prod)** | local postgres | PostgreSQL URL; `postgres://` and `postgresql://` are converted to psycopg 3 automatically |
| `JWT_SECRET_KEY` | **yes (prod)** | dev placeholder | Signs access tokens; random, 32+ characters |
| `APP_ENV` | | `development` | `production` enables strict checks and disables the sandbox route (also implied on Render) |
| `LOG_LEVEL` | | `INFO` | JSON log level |
| `ENABLE_SANDBOX_SIMULATION` | | `true` | Local helper route only |
| `MIN_SPLIT_AMOUNT_KOBO` | | `10000` | Credits below this are recorded but not split |
| `JWT_ALGORITHM` / `ACCESS_TOKEN_EXPIRE_MINUTES` / `REFRESH_TOKEN_EXPIRE_DAYS` | | `HS256` / `30` / `7` | Token settings |
| `PAYMENT_PROVIDER` | | `paystack` | `paystack` or `hepaid` |
| `PAYSTACK_SECRET_KEY` | for payments | | Paystack **test** secret key (`sk_test_…`); also verifies webhooks |
| `PAYSTACK_BASE_URL` | | `https://api.paystack.co` | |
| `HEPAID_SECRET_KEY` / `HEPAID_WEBHOOK_SECRET` / `HEPAID_BASE_URL` | if HePaid | test base URL | HePaid test key, `whsec_` webhook secret |
| `DOJAH_APP_ID` / `DOJAH_SECRET_KEY` | for KYC | | Dojah sandbox credentials |
| `DOJAH_WEBHOOK_SECRET` | | falls back to secret key | Dojah webhook signing |
| `DOJAH_BASE_URL` | | `https://sandbox.dojah.io` | |
| `EMAIL_PROVIDER` | | `resend` | `smtp` or `resend` |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` / `SMTP_FROM` | if smtp | port `587` | 587 = STARTTLS, 465 = TLS |
| `RESEND_API_KEY` / `EMAIL_FROM` | if resend | | |
| `SCHEDULER_INTERVAL_SECONDS` | | `0` (off) | In-process scheduler interval |
| `SCHEDULER_TOKEN` | | empty (trigger disabled) | Secret for the external cron trigger |

**Where to get the keys** (test mode only):
- **Paystack:** dashboard, switch on **Test Mode**, then **Settings → API Keys & Webhooks**, then **Test Secret Key**.
- **Dojah:** dashboard, switch to **Sandbox**, then the **Developers / API Keys** section: App ID and secret key.
- **ZeptoMail:** SMTP credentials were supplied with the assessment brief.
- **HePaid:** console, then Products, then API keys (Test, Secret).

---

## 15. Tests

```bash
pytest -q --tb=short                                                   # fast, in-memory SQLite
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/paysplit_test pytest -q   # same suite on real PostgreSQL
```

`TEST_DATABASE_URL` must point at a **disposable** database, because it is wiped before each test. Running on PostgreSQL matters: it caught enum and migration bugs that SQLite hid.

**What is covered (73 tests):**
- **Split math:** fixed and percentage composition, rounding down, priority and tie order, skip on insufficient funds, remainder, over-allocation rejection.
- **Split engine and pay-in:** signed webhook to credit, ledger, split and transfer.
- **Idempotency:** duplicate event id, the same deposit under a new event id, run-now, tier-limit skip.
- **Ledger:** balanced postings, derived balances, idempotency key, immutability.
- **Transfers:** monotonic webhook status, reversal accounting, retry that reconciles before paying again.
- **Scheduler:** recovers unsplit credits and reconciles stale transfers; token protection.
- **Auth and authorization:** register, verify, login, refresh rotation, reset, rate limiting, ownership 404s, spoof-proof client IP.
- **KYC:** gating, Dojah webhook signature, tier upgrade, BVN match before provisioning.
- **Features:** wallets, beneficiaries, rules CRUD and validation; dashboard, transactions, receipts, CSV; notifications; data export masking.
- **Adapters:** Paystack, HePaid, Dojah, Resend and SMTP, with the network mocked.
- **Migrations, config and docs:** config validation, database URL normalization, migration metadata, and checks that the OpenAPI and Postman files match the app.

More: [docs/testing.md](docs/testing.md).

---

## 16. Deploy to Render

[render.yaml](render.yaml) is a Render Blueprint: a free web service plus a free PostgreSQL database, both in **Frankfurt**.

| Setting | Value |
|---|---|
| Runtime | Python **3.12.10** (pinned by `.python-version`; otherwise Render picks 3.14) |
| Build command | `pip install -r requirements.txt` |
| Start command | `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health check path | `/health` |

**Steps**
1. Push to GitHub. In Render, choose **New → Blueprint** and select the repo, or create a Web Service and PostgreSQL by hand with the settings above.
2. In the service's **Environment**, set:
   - `DATABASE_URL`: the database's **Internal Database URL**.
   - `JWT_SECRET_KEY`: a new random value. Don't reuse your local one.
   - `APP_ENV=production`, `PAYMENT_PROVIDER=paystack`, `PAYSTACK_SECRET_KEY`.
   - `DOJAH_APP_ID`, `DOJAH_SECRET_KEY`.
   - `EMAIL_PROVIDER=smtp` and the five `SMTP_*` values.
   - `SCHEDULER_INTERVAL_SECONDS=300`, `SCHEDULER_TOKEN`.
3. Deploy. The log should show the Alembic migrations, then `Application startup complete`. `/health` should return `{"status":"ok","database":"ok"}`.
4. **Paystack webhook:** in the dashboard (Test Mode), go to **Settings → API Keys & Webhooks**. Set the **Test Webhook URL** to `https://<your-service>.onrender.com/api/v1/webhooks/payments/paystack`.
5. **Optional cron:** on cron-job.org (free), call `POST https://<your-service>.onrender.com/api/v1/internal/scheduler/run` every 15 minutes with the header `X-Scheduler-Token: <SCHEDULER_TOKEN>`.

The app converts Render's `postgres://` URL to psycopg 3. It uses TLS when offered (`sslmode=prefer` inside Render; `require` for external `*.render.com` hosts), and an `sslmode` in the URL always wins. Free Render databases expire after 30 days.

---

## 17. Assessment requirements checklist

| Requirement (Role Brief / Project Scope) | Status | Evidence |
|---|---|---|
| Sign up, sign in, sessions, password reset | Done | §6, `/api/v1/auth/*` |
| Authorization on every protected endpoint | Done | §6, §10 |
| KYC (NIN/BVN + liveness) via a real Nigerian sandbox | Done | Dojah, §5 |
| Disbursement blocked until verified; tiered limits | Done | §5, `kyc_tier_limits` |
| Collection account; pay-in triggers the split; no debit of the user's bank | Done in code; live blocked by Paystack DVA enablement | §3, §12, §18 |
| CRUD for wallets, beneficiaries, split rules (fixed and/or %) | Done | §4, §11 |
| Split automatically on pay cycle and manually; never double-runs | Done | §3, §8 |
| Send to beneficiaries and move to savings via the sandbox | Done (transfers via provider; savings in ledger) | §3 |
| History, balances, receipts and statements | Done (CSV; no PDF) | §11 |
| Accurate money, rounding defined, nothing lost or created | Done | §3, §4 |
| Auditable record of every movement and balance | Done | ledger + `audit_logs` |
| Transfers safe to retry; webhook and delay handling | Done | §7 |
| Reconciliation against the provider | Done | §7 |
| Notifications and transactional emails | Done (no monthly summary or upcoming-split reminder) | §9 |
| Rate limiting, input validation, secrets and PII handling | Done | §10 |
| Data export | Done | `/api/v1/profile/export` |
| Health checks and structured logging | Done (no Sentry) | `/health`, JSON logs |
| README, OpenAPI, Postman | Done | this file, `docs/` |
| Live deployment on a free host | Done | Render URL above |
| Tool-choice writeup | Done | [docs/tool_choice_writeup.md](docs/tool_choice_writeup.md) |
| 3–5 minute demo | Script ready | [docs/demo-script.md](docs/demo-script.md) |

---

## 18. Known limitations

- **Paystack dedicated accounts need enabling.** Until Paystack turns on Dedicated NUBAN for the account, collection accounts can't be created live. The fix is a support request to Paystack, or switching `PAYMENT_PROVIDER=hepaid` once a HePaid webhook secret is available.
- **No deposit-simulation API.** Neither payment sandbox lets an API create a test deposit. Pay-ins come from the provider's dashboard or test bank. The local `sandbox/simulate-payin` route is disabled in production and is not a deposit.
- **Test transfer settlement** depends on the provider's test balance. A HePaid test transfer returned 422 (no test balance).
- **Not built:** monthly split-summary email, "upcoming split" reminder, PDF statements (CSV exists), Sentry error tracking, MFA.
- **Rate limiting is in memory.** That is correct for one instance (Render free tier). Several instances would need a shared store such as Redis.

---

## 19. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `{"detail":"Not Found"}` | Wrong path. The API lives under `/api/v1/...`; start from `/docs` |
| First request very slow | Render free instance waking up; wait up to a minute |
| `403 Email verification is required` | Verify the email first (`/auth/verify-email`) |
| `403 KYC approval is required` | Complete KYC; money actions need tier 1 |
| `502 Dedicated NUBAN is not available for your business` | Paystack hasn't enabled dedicated accounts; contact Paystack support |
| `400 Mismatched payment provider` on a webhook | The URL's `{provider}` doesn't match `PAYMENT_PROVIDER` |
| `401 Invalid payment webhook signature` | Wrong key or secret, or the body was altered before reaching the app |
| `RuntimeError: DATABASE_URL is missing or invalid` at startup | Set `DATABASE_URL` (Render: Internal Database URL) |
| `RuntimeError: JWT_SECRET_KEY is missing or too short` | Set a random value of 32+ characters |
| Local `could not translate host name "dpg-…"` | That is Render's internal URL; use a local PostgreSQL URL in `.env` |
| `password authentication failed` locally | Wrong password in `DATABASE_URL`, or special characters not URL-encoded |
| Emails not arriving | Check spam. With Resend and no verified domain, mail only reaches your own Resend address; use `EMAIL_PROVIDER=smtp` |

---

## 20. Project structure and further docs

```
app/
  api/health.py          / and /health
  api/v1/                routers (auth, profile, accounts, wallets, beneficiaries, rules,
                         splits, transfers, transactions, notifications, webhooks, internal, sandbox)
  core/                  config, security (JWT, hashing, masking), rate limiting, logging, dependencies
  models/                SQLAlchemy models (users, KYC, ledger, split, transfers, notifications)
  schemas/               Pydantic request/response models
  services/              business logic (see §2)
  ports/ adapters/       provider interfaces and implementations
  workers/               scheduler cycle + runner
alembic/versions/        0001 schema + seeds, 0002 notifications, 0003 ledger immutability trigger
scripts/                 smoke_payment, export_openapi, export_postman
tests/                   73 tests (SQLite or PostgreSQL)
docs/                    see below
render.yaml  .python-version  requirements.txt  requirements-dev.txt  .env.example
```

| Document | Contents |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Layers, modules and step-by-step flows |
| [docs/database.md](docs/database.md) | Every table, constraint and index, plus ledger design |
| [docs/providers.md](docs/providers.md) | Verified provider capabilities and doc links |
| [docs/decisions.md](docs/decisions.md) | Decision log and stack rationale |
| [docs/tool_choice_writeup.md](docs/tool_choice_writeup.md) | Required tool-choice writeup |
| [docs/testing.md](docs/testing.md) | Test strategy and how to run |
| [docs/requirements.md](docs/requirements.md) | Condensed assessment requirements |
| [docs/demo-script.md](docs/demo-script.md) | 3–5 minute demo walkthrough |
| [docs/progress.md](docs/progress.md) | Current status and remaining actions |
