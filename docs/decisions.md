# PaySplit Backend — Decision Log & Tool-Choice Rationale

**Date:** 2026-12-10  
**Status:** Planning phase (awaiting user approval before implementation)

---

## 1. Product & Engineering Decisions

### D-01: Git Branching & Commit Workflow
- **Decision:** All implementation happens on feature/task branches, never on `main`. Each roadmap task gets its own branch (starting with `chore/project-setup`), committed locally only—no merges and no pushes.
- **Rationale:** Keeps `main` clean, isolates each task's diff for review, and matches the assessment's manual-push workflow.

### D-02: Payment Provider Strategy (Paystack Test Mode; HePaid Adapter Available)
- **Decision:** Use Paystack Test Mode as the default local and Render provider until a HePaid end-to-end sandbox flow is confirmed. HePaid's public documentation is reachable and the adapter follows its documented API contract, but the docs do not confirm NGN virtual-account availability in test mode or explain deposit simulation/funding. Nigerian virtual-account creation requires BVN or NIN, which this app does not send as raw identity data.
- **Rationale:** Choose the provider with documented test account/deposit flows for the deployment. Keep HePaid isolated behind the same port, and do not claim unconfirmed sandbox capabilities.

### D-03: Split Trigger & Scheduler Role
- **Decision:** Each confirmed pay-in webhook triggers **one** split execution for that specific incoming credit, idempotent on the provider transaction reference. No once-per-month guard; a configurable minimum salary amount is supported. A background scheduler acts as a safety net: it picks up confirmed-but-unprocessed credits (missed webhooks/runs) and reconciles pending transfers, never double-running for the same credit.
- **Rationale:** Directly supports sandbox pay-in demos while ensuring reliability against missed or duplicated webhooks.

### D-04: KYC Gating & Tiered Limits
- **Decision:** Follow PRD FR-04/FR-06 strictly. Nigerian users choose **BVN or NIN** plus liveness via the `VerificationProvider` adapter (Dojah sandbox). Virtual account provisioning, split rule activation, and all disbursements are blocked until KYC status is `approved`. Wallets, beneficiaries, and rules may be created/edited as `draft` before approval. Also maintain a small configurable `kyc_tier_limits` table (per-transfer and daily caps by tier) enforced at execution time.
- **Rationale:** Satisfies both PRD compliance gating and the Scope/Role Brief expectation of tiered limits.

### D-05: Wallets as Internal Double-Entry Ledger Accounts
- **Decision:** Wallets are **internal double-entry ledger accounts** backed by the user's single dedicated collection account balance. Wallet allocations and wallet-to-salary-account moves are instant internal ledger entries. Only beneficiary payouts trigger external transfers via `PaymentProvider`. *(Note: carry this rationale into the final tool-choice writeup.)*
- **Rationale:** Keeps savings movements atomic, reversible, and provider-agnostic without depending on external sub-account APIs, while preserving full double-entry auditability.

### D-06: Rounding & Priority Tie-Breaker
- **Decision:** Percentage allocations **floor to integer kobo** (`(salary_kobo * percentage_bps) // 10000`). Any unallocated or sub-kobo remainder stays in the collection account. When two active rules share the same priority, the **earlier `created_at`** wins, with **`id` ascending** as deterministic secondary tie-breaker.
- **Rationale:** Floor rounding guarantees total allocations can never exceed available funds; deterministic tie-breaking guarantees reproducible execution order.

### D-07: Over-Allocation & Insufficient-Funds Handling
- **Decision:** Reject rule creation or activation when `amount_kobo <= 0`, `percentage_bps <= 0` or `> 10000`, or when total **active percentage rules exceed 100%** (`10000` bps). Mixed fixed + percentage rules are allowed because fixed-amount feasibility depends on the incoming credit size. At execution time, the engine enforces never exceeding available funds and skips any rule whose full requested amount exceeds remaining funds, recording `requested_amount_kobo` and `available_amount_kobo`. Provide an optional split-preview endpoint using the same engine logic.
- **Rationale:** Prevents obviously invalid rule sets upfront while handling variable salary amounts gracefully at runtime.

### D-08: Admin Endpoints, Sandbox Simulation & Statements
- **Decision:** Skip separate admin auth/dashboard endpoints. Add a **sandbox-only** simulate pay-in endpoint guarded by an environment flag (`ENABLE_SANDBOX_SIMULATION=true` / `APP_ENV != "production"`) if the provider supports simulation. Deliver **JSON transaction receipts** and **CSV account statements**; PDF statement generation is an optional last task if time permits.
- **Rationale:** Focuses the 3-day timebox on core money correctness, security, and integrations rather than admin UI CRUD or PDF layout.

---

## 2. Stack & Tool-Choice Rationale

| Area | Choice | Rationale |
| --- | --- | --- |
| **Language & Framework** | Python 3.11+ & FastAPI | Fast development, strict Pydantic v2 validation, automatic OpenAPI 3.1 spec (required deliverable), async-ready HTTP clients. |
| **Database & ORM** | PostgreSQL + SQLAlchemy 2.0 + Alembic | ACID transactions, `SELECT ... FOR UPDATE` row locking, partial/unique constraints for idempotency, clean schema migrations. |
| **Testing** | Pytest + `httpx` | Fast unit and integration testing against a real PostgreSQL test database. |
| **KYC Sandbox** | Dojah (`sandbox.dojah.io`) | Free Nigerian sandbox supporting BVN, NIN, liveness/selfie, and HMAC-SHA256 webhooks (`x-dojah-signature`). |
| **Payment Sandbox** | Paystack Test Mode by default; HePaid adapter remains available | Use the documented test provider until HePaid NGN virtual-account/deposit behavior is confirmed. |
| **Transactional Email** | Resend (`api.resend.com`) | Free tier (3,000/mo, 100/day) with immediate API access and simple REST API. |
| **Hosting & DB** | Render (Web Service + PostgreSQL) | Free tier supports Python/FastAPI and managed PostgreSQL with zero credit card required for assessment demo. |
| **Rate Limiting** | `slowapi` (or lightweight Redis/in-memory limiter) | Protects auth, email-resend, and webhook/sensitive endpoints; exact dependency will be confirmed before adding. |
