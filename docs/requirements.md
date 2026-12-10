# PaySplit Backend — Condensed Requirements & Scope Priority

Source documents reviewed: `CLAUDE.md`, `docs/source/PaySplit_Role_Backend.docx`, `docs/source/PaySplit_Project_Scope.docx`, `docs/source/PaySplit PRD.docx` (v1.2).  
Assessment timebox: **3 days** (API-only backend; correctness and security over breadth).

---

## 1. Prioritized Requirements by Area

### Authentication & Access Control
| Requirement | Priority | Reason |
| --- | --- | --- |
| Sign up (first/last name, email, password), sign in, JWT/session management, password reset | **must** | Core security baseline required by Role Brief, Scope, and PRD FR-01. |
| Email verification flow (token/code, resend with rate limit) | **must** | Gates onboarding progression per PRD FR-01/FR-02. |
| Role-based access control & ownership checks on every protected endpoint | **must** | Non-negotiable security requirement (FR-26, CLAUDE.md). |
| Rate limiting on auth and sensitive endpoints | **must** | Explicitly required by Scope §6 and CLAUDE.md. |
| MFA (multi-factor authentication) | **skip** | Listed as a bonus in Scope §4; unnecessary for 3-day assessment. |

### KYC & Financial Eligibility
| Requirement | Priority | Reason |
| --- | --- | --- |
| Adapter interface (`VerificationProvider`) + region router | **must** | Graded architectural requirement in Scope Appendix B and CLAUDE.md. |
| Nigeria KYC adapter (BVN or NIN + liveness check via real free sandbox) | **must** | Required for Nigerian candidates in Role Brief §1 and Scope §3.1. |
| KYC status tracking (`not_started`, `in_progress`, `pending_review`, `action_required`, `approved`, `rejected`) & webhook/polling | **must** | Needed to reflect authoritative provider state (FR-05). |
| Backend enforcement blocking financial execution until KYC is approved | **must** | Core compliance/security rule (FR-06, CLAUDE.md). |
| Masking sensitive PII (BVN/NIN, account numbers) in responses and logs | **must** | Required by CLAUDE.md and FR-05/FR-26. |
| International KYC adapter | **skip** | Out of scope for Nigeria-path 3-day timebox; keep interface ready via router. |
| Tiered transaction limits for unverified users | **skip** | Conflicts with PRD FR-06 full block; verify post-KYC limits only if needed. |

### Salary Collection Account & Expected Salary Date
| Requirement | Priority | Reason |
| --- | --- | --- |
| Dedicated virtual collection account provisioning via payment sandbox (post-KYC) | **must** | Primary funding source for PaySplit v1 (Role Brief §3, FR-07). |
| Simulate incoming salary pay-in via payment sandbox & confirm via webhook | **must** | End-to-end trigger for split execution (Role Brief §3, FR-07). |
| Expected monthly salary date CRUD (day 1–31, month-end clamping) | **should** | Informational display only (FR-08); quick to add, does not trigger splits. |

### Wallets & Beneficiaries
| Requirement | Priority | Reason |
| --- | --- | --- |
| Wallets CRUD (name, category, optional target amount, description; block delete if non-zero/pending) | **must** | Core split destination and goal tracking (FR-09, FR-10). |
| Beneficiaries CRUD (name, category, bank, account number, optional narration, bank account lookup) | **must** | Core external payout destination (FR-12, FR-13). |
| Move funds from Wallet back to salary collection account | **should** | Marked "Should have, subject to provider support" in PRD FR-11; internal ledger move if wallets are ledger-only. |

### Split Rules & Split Engine
| Requirement | Priority | Reason |
| --- | --- | --- |
| Split rules CRUD (one rule per destination, fixed or percentage, priority 1–10, active/paused/draft) | **must** | Core product feature (FR-14 to FR-17). |
| Deterministic execution engine (ascending priority, percentage on original confirmed salary, skip if insufficient funds, remainder stays in collection account) | **must** | The primary graded "hard part" (Scope §5, FR-18, FR-19). |
| Reject invalid rule sets (e.g., negative/zero values, >100% total percentage, duplicate rule for same destination) | **must** | Required by CLAUDE.md and FR-14/FR-15. |
| Automatic split on confirmed salary pay-in + manual `Run Now` on eligible unallocated funds | **must** | Required by Role Brief §3 and FR-18. |
| Pay-cycle / salary-payment single-execution guard (DB constraints + locking) | **must** | Non-negotiable money rule in CLAUDE.md and FR-28. |
| Scheduled background check / missed-run reconciliation job | **should** | Scope §5 mentions scheduler; needed for reconciling pending transfers/webhooks, though pay-ins trigger splits. |

### Ledger, Payments, Webhooks & Reconciliation
| Requirement | Priority | Reason |
| --- | --- | --- |
| Payment adapter interface (`PaymentProvider`) behind provider-agnostic core | **must** | Graded architecture requirement (Scope Appendix B, CLAUDE.md). |
| Double-entry immutable ledger (integer minor units / kobo, derived balances, reversing entries) | **must** | Non-negotiable money rule (CLAUDE.md, FR-27). |
| Idempotent external beneficiary transfers (never pay twice on retry) | **must** | Non-negotiable money rule (CLAUDE.md, FR-28). |
| Webhook endpoint with signature verification, duplicate/out-of-order tolerance, monotonic status transitions | **must** | Required by CLAUDE.md and FR-28. |
| Reconcile pending/uncertain transfers with provider before retry + surface mismatches | **must** | Required by CLAUDE.md and Scope §5. |

### History, Receipts, Statements & Dashboard Summary
| Requirement | Priority | Reason |
| --- | --- | --- |
| Dashboard summary endpoint (balances, salary received, allocated, remaining, next expected date, recent activity) | **must** | Primary read endpoint for web/mobile clients (FR-21). |
| Paginated, filterable transaction history & split execution breakdown endpoints | **must** | Required by Role Brief §3, FR-20, FR-22. |
| Structured JSON transaction receipt endpoint | **must** | Required by Role Brief §3 and FR-23. |
| CSV account statement export | **should** | Lightweight to implement in Python stdlib (`csv`) and satisfies statement export (FR-22/FR-23). |
| PDF statement / receipt generation | **skip** | Adds heavy dependency/time cost for a 3-day API assessment; CSV + JSON receipt covers the need. |

### Notifications, Audit Log & Observability
| Requirement | Priority | Reason |
| --- | --- | --- |
| Transactional emails (verify email, KYC result, split summary/receipt, failed transfer alert) via free sandbox | **must** | Explicitly required by Role Brief §3 and Scope §6. |
| In-app notification records (list / mark read) + notification preferences | **should** | Scope §6 & FR-24 mention in-app + email; simple DB table if time permits. |
| Push notifications & SMS | **skip** | Explicitly optional in Scope §6/§14. |
| Immutable audit log for sensitive actions (auth/logins, KYC, rule changes, disbursements, admin actions) | **must** | Required by CLAUDE.md Security baseline and Scope §6. |
| Structured logging (no PII/secrets) + `/health` endpoint | **must** | Required by Scope §6 and CLAUDE.md. |

### Admin Capabilities
| Requirement | Priority | Reason |
| --- | --- | --- |
| Admin auth & separate admin endpoints (list users/KYC status, view salary txns/splits, trigger test salary pay-in) | **should** | PRD FR-29–FR-32 mark Must-have, though Role Brief relies on sandbox pay-in simulation; a minimal admin role/endpoints is useful for demoing. |
| Admin forgot-password & profile-edit UI flows | **skip** | Low value for 3-day backend assessment if admin user is seeded or role-based. |

### Deliverables & Testing
| Requirement | Priority | Reason |
| --- | --- | --- |
| Automated Pytest suite (unit tests for split/ledger/rounding + integration tests) | **must** | Graded in Role Brief/Scope §6 and CLAUDE.md. |
| OpenAPI spec (auto-generated by FastAPI) + Postman collection or curl examples | **must** | Explicit deliverable in Role Brief §3. |
| Live deployment on free host + PostgreSQL + README + tool-choice writeup | **must** | Explicit deliverables in Role Brief §3 and Scope §12. |

---

## 2. Conflicts & Ambiguities Between Source Documents

1. **What triggers an automatic split (any pay-in vs. confirmed salary vs. monthly schedule)?**
   - *Role Brief (§3)* says a simulated pay-in to the collection account triggers the split.
   - *Project Scope (§4)* says "Run the split automatically on a pay cycle (monthly) and on a manual 'run now'".
   - *PRD v1.2 (FR-08, FR-18, §14)* states the expected salary date is an estimate only and never triggers a split; only a *confirmed, qualifying salary payment* triggers it, while §14 leaves open how to distinguish salary from other credits.
2. **Unverified user permissions (complete block vs. tiered limits)**
   - *Role Brief (§3)* and *Project Scope (§3)* mention "disbursement is blocked until a user is verified; unverified users face tiered limits."
   - *PRD v1.2 (FR-06, §9.5)* blocks *all* restricted financial actions (activating/running rules, external transfers, receiving into virtual account where KYC is required, wallet-to-salary moves) until KYC is approved, with no tiered limits defined.
3. **Nigeria KYC identifiers (BVN and/or NIN)**
   - *Role Brief (§1)* and *Project Scope (§3.1)* say "NIN/BVN + a liveness check" / "NIN and/or BVN".
   - *PRD v1.2 (FR-04)* specifies the user chooses *either* BVN *or* NIN (not both), followed by liveness.
4. **Over-allocated rule sets (reject at creation vs. skip at execution)**
   - *CLAUDE.md* and *Project Scope (§5)* say "Reject invalid or over-allocated rule sets."
   - *PRD v1.2 (FR-15, FR-19)* allows mixed fixed + percentage rules and handles insufficient funds at execution time by skipping rules that cannot be fully covered. (Total percentages > 100% can always be rejected at creation, whereas fixed + percentage depends on the incoming salary amount.)
5. **Wallet-to-salary movement & how Wallets are held**
   - *Role Brief (§3)* says "move funds to savings via the payment sandbox."
   - *PRD v1.2 (FR-11, §9.3, §14)* treats Wallets as internal PaySplit destinations (ledger-tracked, unless the provider supports sub-accounts) and marks moving money back to the salary account as "Should have, subject to provider support."
6. **Rounding method & priority tie-breaker**
   - *CLAUDE.md* and *PRD v1.2 (§14)* note that the rounding method is undefined (only that rounding must never exceed available funds) and mark the equal-priority tie-breaker (earlier-created rule) as still to be confirmed.
7. **Admin dashboard scope**
   - *PRD v1.2 (FR-29–FR-33)* specifies a full separate admin system (auth, forgot password, user/transaction inspection, admin-initiated pay-ins).
   - *Role Brief* and *Project Scope* do not mention an admin dashboard and instead expect sandbox pay-in simulation.
8. **Receipts & Statements format**
   - *Project Scope (§6)* and *PRD (FR-22, FR-23)* specify both CSV and PDF statements; *Role Brief (§3)* says "receipts/statements" without mandating PDF.

---

## 3. Open Questions Needing Your Decision

1. **Split trigger:** Should *every* confirmed pay-in webhook to the user's virtual collection account automatically trigger the split (simplest for sandbox demo, matches Role Brief), or should we also require a salary-flag / minimum-threshold / single-split-per-calendar-month rule?
2. **KYC & virtual account gating:** Should we follow PRD FR-04/FR-06 strictly—user picks **BVN or NIN** + liveness, and **all** virtual account provisioning / rule activation / disbursement is blocked until KYC is `approved`—or should unverified users get a virtual account with a lower transaction limit?
3. **Wallets storage model:** Should Wallets be **internal ledger accounts** backed by the single collection account balance (so "move to savings" and "move back to salary account" are instant internal double-entry ledger transfers), or should we attempt provider sub-accounts if HePaid supports them?
4. **Rounding & tie-breaker:** Do you approve **floor rounding to integer kobo** (e.g., `int(salary_kobo * pct_bps // 10000)`—guarantees allocations never exceed available funds, with any sub-kobo remainder staying in the collection account) and **earlier-created rule wins** on equal priority?
5. **Over-allocated rules:** Should we reject rule sets at creation/activation only when **total active percentages > 100%** (since fixed amounts depend on salary size), and let the engine's insufficient-funds skip logic handle fixed + percentage overflow at runtime?
6. **Admin endpoints:** Should we include a lightweight `admin` role (e.g., list users/KYC, view splits, trigger a sandbox pay-in via API) for easier testing/demo, or skip admin auth and rely purely on user endpoints + provider sandbox simulation?
7. **Statements:** Is **JSON receipts + CSV statement export** sufficient for the 3-day assessment, or do you want PDF generation included too?
