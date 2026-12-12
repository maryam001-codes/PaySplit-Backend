# Demo script (3–5 minutes)

Use the live Render URL and `/docs` (Swagger UI). Never show `.env`, keys or a real BVN/NIN on screen.

1. **Health (15s).** `GET /health` shows `status: ok, database: ok`.
2. **Auth (40s).** Register, open the verification email, `POST /auth/verify-email`, then log in. Point out the
   rate limit (429 after repeated bad logins) and the `security.login` notification.
3. **KYC (40s).** Set your country in the profile, then `POST /kyc/start` with Dojah's sandbox test BVN. Show that
   provisioning and run-now are blocked (403) until KYC is approved. Tier 0 has no disbursement; tier 1 has
   per-transfer and daily limits.
4. **Collection account (30s).** `POST /salary-account/provision`. With Paystack this returns a test dedicated
   account once Paystack has enabled Dedicated NUBAN for the business. Until then, show the clear 502 message and
   explain the provider limitation, and that the adapter swap is one env var (`PAYMENT_PROVIDER`).
5. **Rules (40s).** Create a savings wallet and a beneficiary (the bank name is looked up through Paystack). Add a
   10% wallet rule and a fixed beneficiary rule. Show `POST /split-rules/preview`, then an over-allocated rule set
   being rejected.
6. **Pay-in and split (50s).** Pay into the dedicated account from Paystack's test tools, which sends a signed
   `charge.success` webhook. Show the tests (`pytest -q`) if the account is not yet enabled.
   Show the split result, the remainder staying in the collection account, and a skipped rule with requested
   vs available amounts. Send the same webhook again and get `already_processed`: no double payment.
7. **Records (40s).** `GET /dashboard`, `/transactions`, a receipt, `/statements/export.csv`, and
   `/notifications`. Mention that ledger rows are immutable (a database trigger) and balances come from the ledger.
8. **Close (15s).** Show `GET /profile/export` (data export, identifiers masked) and the tool-choice writeup. Then
   state the honest limits: Paystack dedicated accounts need enabling, and HePaid was dropped over its webhook secret.
