# PaySplit Backend — Verified Provider Capabilities

**Date verified:** 2026-12-12
**Policy:** Only capabilities verified directly from official documentation are marked as confirmed. Nothing is assumed.

---

## 1. Payment Gateway — HePaid Test Endpoint (built, not used live)

- **Official documentation:** https://hepaid-docs.tobee.dev/
  - [Quickstart](https://hepaid-docs.tobee.dev/quickstart.md)
  - [API introduction](https://hepaid-docs.tobee.dev/api-reference/introduction.md)
  - [Webhooks](https://hepaid-docs.tobee.dev/webhooks.md) and [event types](https://hepaid-docs.tobee.dev/webhooks/event-types.md)
  - [Create virtual account](https://hepaid-docs.tobee.dev/api-reference/virtual-accounts/create-virtual-account.md)
  - [Resolve bank account](https://hepaid-docs.tobee.dev/api-reference/transfers/resolve-bank-account.md)
  - [Create transfer](https://hepaid-docs.tobee.dev/api-reference/transfers/create-transfer.md)
- **Status:** The documentation is reachable. The documented test API base is `https://hepaid-be-dev-14573850302.europe-west1.run.app/v1`.
- **API contract:** Bearer secret-key authentication; all writes require `Idempotency-Key`. Resolve the recipient bank account before a transfer and use the returned account name. Webhook signatures use `HePaid-Signature: t=<unix>,v1=<hex>` and HMAC-SHA256 over `{t}.` plus the raw body with the endpoint's `whsec_` secret. The five-minute timestamp window is a local replay defense. Event `id` is stable across retries and must be used for deduplication.
- **Sandbox status:** **Verified on 2026-12-12 against the real HePaid test sandbox:** with a test secret key, `POST /v1/virtual-accounts` with a BVN in `identity` returns an `Active` NGN account in `Test` mode (gateway Monnify), and `GET /v1/balances` returns 200. A test transfer returned HTTP 422, most likely `transfers_not_available` because the test balance is empty. The docs do not explain how to fund a test balance. **Still unconfirmed:** depositing into a test virtual account (the docs describe Monnify's bank simulator only for wallets), funding the test balance, and whether test transfers settle.
- **Impact:** HePaid is the default provider (`PAYMENT_PROVIDER=hepaid`). At provisioning the user re-enters the BVN/NIN that passed KYC; the app checks it against the stored hash, forwards it to HePaid once, and never stores or logs it. Pay-ins arrive as signed `virtual_account.credited` webhooks. The in-app `sandbox/simulate-payin` route is disabled in production and is not a HePaid deposit.

---

## 1b. Selected Payment Provider — Paystack (Test Mode)

- **Live status (checked against the real API on 2026-12-12):**
  - Test secret key valid: `GET /bank` and `GET /balance` return 200.
  - The live Render service verifies Paystack-signed webhooks: a correctly signed event returned 200, and unsigned ones return 401.
  - **Blocked:** `POST /dedicated_account` returns 403 "Dedicated NUBAN is not available for your business". Paystack must enable dedicated virtual accounts on the business (ask in dashboard support) before users can get a salary account.
  - Bank-name lookup works with real account numbers (a made-up number returns 422, as expected).
- **Why Paystack and not HePaid:** HePaid test virtual accounts work, but the webhook signing secret (`whsec_`) could not be obtained from the HePaid console. Without it no pay-in or transfer webhook can be verified, so HePaid could not complete the flow.

- **Official Documentation:**
  - Dedicated Virtual Accounts: https://paystack.com/docs/payments/multi-split/ or https://paystack.com/docs/api/dedicated-virtual-account/
  - Transfers & Recipients: https://paystack.com/docs/transfers/single-transfers/
  - Resolve Account Number: https://paystack.com/docs/api/verification/
  - Webhooks & Signature Verification: https://paystack.com/docs/payments/webhooks/
- **API Base URL:** `https://api.paystack.co`
- **Free Tier / Test Mode:** Free developer account with Test Mode (`sk_test_...`). No real money moves.
- **Verified Capabilities:**
  - **Dedicated Virtual Accounts (DVAs):** Confirmed (`POST /dedicated_account`, using `preferred_bank: "test-bank"` in test mode). Fires `dedicatedaccount.assign.success` / `dedicatedaccount.assign.failed`.
  - **Simulating a Pay-In:** Paystack Test Mode simulates DVA pay-ins via the Paystack Dashboard / Demo Bank interface (firing `charge.success`), rather than a public REST simulate-payin endpoint.
  - **Bank Account Lookup:** Confirmed (`GET /bank/resolve?account_number=...&bank_code=...`).
  - **Outbound Transfers:** Confirmed (`POST /transferrecipient` with `type: "nuban"`, then `POST /transfer` with `source: "balance"`, `amount` in kobo, `recipient`, and `reference`).
  - **Transfer Status Reconciliation:** Confirmed (`GET /transfer/verify/{reference}`).
  - **Webhooks & Signature Verification:** Confirmed (`x-paystack-signature` header = HMAC-SHA512 of raw request body signed with Paystack Secret Key). Events: `charge.success`, `transfer.success`, `transfer.failed`, `transfer.reversed`.
  - **Idempotency Support:** Confirmed via unique `reference` (16–50 chars `[a-z0-9-_]`) on `POST /transfer`.

---

## 2. Nigerian KYC Provider — Dojah (Sandbox)

- **Official Documentation:**
  - API Reference: https://dojah.mintlify.app/
  - Sandbox & Test Data: https://dojah.mintlify.app/docs/sandbox-test-data
- **Sandbox Base URL:** `https://sandbox.dojah.io`
- **Free Tier / Cost:** Sandbox requests are **free** and use mock/test data without drawing from a paid wallet. (New accounts also receive promotional trial credits for production evaluation.)
- **Authentication:** `AppId` header + raw `Authorization` header (secret key, without `Bearer`).
- **Verified Capabilities:**
  - **BVN Lookup / Validation:** Confirmed (`GET /api/v1/kyc/bvn`, sandbox test BVN `22222222222`).
  - **NIN Lookup / Verification:** Confirmed (`/api/v1/kyc/nin` and `POST /api/v1/kyc/nin/verify` with selfie, sandbox test NIN `70123456789`).
  - **Liveness / Selfie Verification:** Confirmed via Biometric Verification APIs and hosted `kyc_widget` (EasyOnboard).
  - **Webhooks & Signature Verification:** Confirmed for async flows (`POST /api/v1/webhook/subscribe` for `kyc_widget` in sandbox; signed with HMAC-SHA256 in the `x-dojah-signature` header).
  - **Note on media links:** Selfie/document links in webhook payloads expire in ~1 hour.

---

## 3. Transactional Email — ZeptoMail SMTP (selected) and Resend

- **ZeptoMail SMTP** (credentials supplied with the assessment brief): `smtp.zeptomail.com`, port 587 STARTTLS or 465 TLS, sender on `talentnation.ai`. Verified on 2026-12-12: SMTP login succeeded, and a real test email was accepted for delivery. Selected with `EMAIL_PROVIDER=smtp` because it delivers to any address.
- **Resend** (below) remains available with `EMAIL_PROVIDER=resend`. Without a verified domain, the free tier only delivers to the account owner's address.

### Resend

- **Official Documentation:**
  - Docs Index: https://resend.com/docs
  - Send Email API: https://resend.com/docs/api-reference/emails/send-email
  - Account Quotas & Limits: https://resend.mintlify.site/docs/account-management/what-are-resend-account-quotas-and-limits
- **API Base URL:** `https://api.resend.com` (`POST /emails`)
- **Authentication:** `Authorization: Bearer <API_KEY>`
- **Free Tier / Cost:**
  - **3,000 emails/month**, **100 emails/day** (resets midnight UTC).
  - Up to **3 verified domains** and **3 inboxes**.
  - Full API access immediately on the free tier (no approval wait). Note: multiple `To`/`CC`/`BCC` recipients count separately against quota.
  - Testing address `delivered@resend.dev` and `onboarding@resend.dev` sender are documented for quickstart/testing.

---

## 4. Free Hosting & PostgreSQL — Render

- **Official Documentation:**
  - Render Python / FastAPI Guide & Free Tier Docs: https://render.com/docs/deploy-fastapi and https://render.com/docs/free
  - Dashboard: https://dashboard.render.com/
- **Verified Capabilities:**
  - **FastAPI Web Service (Free Tier):** Supported (`Python 3`, `pip install -r requirements.txt`, `uvicorn app.main:app --host 0.0.0.0 --port $PORT`). Includes **750 free instance hours/month**.
  - **Free Tier Limitation (Web Service):** Spins down after **15 minutes of inactivity**; cold starts take ~50 seconds.
  - **PostgreSQL (Free Tier):** Supported and injects `DATABASE_URL` automatically (the app normalizes `postgres://` and `postgresql://` to `postgresql+psycopg://`).
  - **Networking/TLS:** Use the Internal Database URL when the service and database share a region. Render documents optional TLS for internal connections; this app requires it with `sslmode=require` whenever Render sets `RENDER=true`. External URLs also require TLS.
  - **Free Tier Limitation (PostgreSQL):** Free PostgreSQL instances on Render **expire after 30 days** (fine for a 3-day assessment and demo, not permanent production).
