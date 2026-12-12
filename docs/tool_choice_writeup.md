# PaySplit Backend — Tool-Choice Writeup

This document explains the stack, third-party sandboxes, and architectural choices made for the PaySplit Backend assessment.

---

## 1. Core Stack

- **Python 3.12 + FastAPI + Pydantic v2:** FastAPI provides strict request/response validation via Pydantic v2, async HTTP client support for external sandboxes, dependency injection for clean auth/KYC gating, and automatic OpenAPI 3.1 schema generation (`docs/openapi.json` and `/docs`) for separate web and mobile teams.
- **PostgreSQL + SQLAlchemy 2.0 + Alembic:** Chosen for ACID transactions, `BIGINT` minor-unit (`kobo`) storage, `CHECK` constraints, partial unique indexes (one active rule per destination; at most one automatic split per incoming credit), and `SELECT ... FOR UPDATE` row locking to prevent race conditions during splits and transfers.
- **Pytest + `httpx`:** Enables fast unit tests for pure allocation math/ledger invariants alongside full FastAPI integration tests.

---

## 2. Third-Party Sandboxes (Free Tiers, Adapter-Isolated)

All external providers sit behind abstract port interfaces (`app/ports/`) so the split engine, double-entry ledger, and scheduler remain 100% vendor-agnostic:

1. **Payments (`PaymentProvider` — Paystack test mode live; HePaid behind the same port):**
   - `PaystackAdapter` (`app/adapters/payments/paystack.py`) runs on the live deployment: dedicated virtual accounts, bank lookups, transfers, and HMAC-SHA512 `x-paystack-signature` webhooks signed with the secret key. Live check: the key is valid and signed webhooks verify. Dedicated accounts are blocked until Paystack enables "Dedicated NUBAN" for the business.
   - `HePaidAdapter` (`app/adapters/payments/hepaid.py`) was built first because the brief names HePaid. It was dropped for the live service because its webhook signing secret could not be obtained. It follows the public docs at `https://hepaid-docs.tobee.dev/`: bearer key, `Idempotency-Key` on every write, bank-name lookup before transfers, and timestamped HMAC-SHA256 webhook signatures with event-id deduplication. Test-mode virtual-account creation was verified against the real sandbox; test deposits and transfer settlement are not documented and are marked unconfirmed.
2. **Nigerian KYC (`VerificationProvider` + `RegionKycRouter` — Dojah):**
   - `DojahAdapter` (`app/adapters/verification/dojah.py`) integrates Dojah's free sandbox (`sandbox.dojah.io`) for **BVN or NIN** verification plus liveness status via HMAC-SHA256 (`x-dojah-signature`) webhooks.
   - `RegionKycRouter` selects the adapter by country (`NG -> DojahAdapter`), keeping the verification model normalized and extensible to international providers.
3. **Transactional Email (`EmailProvider` — ZeptoMail SMTP live; Resend available):**
   - `SmtpAdapter` (`app/adapters/email/smtp.py`) uses only the Python standard library (STARTTLS on 587, TLS on 465). It sends through ZeptoMail with the credentials supplied in the brief, so emails reach any address. Verified with a real send.
   - `ResendAdapter` (`app/adapters/email/resend.py`) is the alternative. Its free tier only delivers to the owner's address without a verified domain.
   - Emails cover verification, password reset, KYC outcome, split summary, transfer receipt, and failed-transfer alerts. The same events also create in-app notifications (`/api/v1/notifications`).
4. **Hosting & Database (Render):**
   - `render.yaml` provisions a free Python web service and free PostgreSQL database (`DATABASE_URL` normalized automatically to `postgresql+psycopg://`). Live at https://paysplit-backend-viej.onrender.com (Frankfurt, Python 3.12.10 pinned by `.python-version`). Migrations run on start; `/health` probes the database.

---

## 3. Key Architecture & Money Decisions

- **Wallets as Internal Double-Entry Ledger Accounts:** Wallets (`Savings`, `Emergency`, `Rent`, etc.) are modeled as internal double-entry `ledger_accounts` backed by the user's single dedicated salary collection account balance. Wallet allocations and wallet-to-salary-account movements (`POST /wallets/{id}/move-to-salary`) are atomic, instant internal ledger postings; only beneficiary payouts trigger external transfers via `PaymentProvider`. This keeps savings movements provider-agnostic and prevents partial external-subaccount failures.
- **Double-Entry Ledger & Integer Minor Units:** All monetary amounts are `BIGINT` kobo (`> 0`). Every movement posts a balanced `LedgerTransaction` (`SUM(debits) == SUM(credits)`), and balances are derived from `ledger_entries` rather than mutated in place. Failed external transfers post a `PAYOUT_REVERSAL` entry returning funds to the collection account.
- **Deterministic Split Math & Rounding:** `app/services/split_math.py` is shared between `POST /split-rules/preview` and `SplitEngine`. Rules execute in `priority ASC, created_at ASC, id ASC`. Percentage allocations floor to integer kobo (`(salary_kobo * percentage_bps) // 10000`), ensuring allocations never exceed available funds. Insufficient-funds rules are skipped completely with `requested_amount_kobo` and `available_amount_kobo` recorded, and any remainder stays in the collection account.
- **Idempotency & Reconciliation:** Pay-in webhooks deduplicate on `(provider, event_id)` in `webhook_events` and `(provider, provider_tx_ref)` in `incoming_credits`, and `split_executions` enforces a partial unique index on `incoming_credit_id`. `TransferService.retry_transfer` always reconciles with `PaymentProvider.get_transfer_status` before retrying with the same `idempotency_key`, and `app/workers/scheduler.py` acts as a safety net for missed credits and stale pending transfers.
- **Dependency Minimalism:** Password hashing uses Python stdlib `hashlib.scrypt` + `hmac.compare_digest`, CSV statements use stdlib `csv`, and rate limiting uses an in-memory sliding window (`app/core/rate_limit.py`) to keep the dependency footprint minimal for a 3-day assessment.
