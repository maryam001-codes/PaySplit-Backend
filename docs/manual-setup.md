# PaySplit Backend — Manual Setup Guide

This guide gives you plain, step-by-step instructions to connect PostgreSQL 19 on Windows, set up `.env`, get your provider keys, configure webhooks, test the app end-to-end, and deploy to Render.

---

## Do These First (In Order)

1. **Install `psycopg[binary]` in `.venv` and create the `paysplit` database** in PostgreSQL 19, then set `DATABASE_URL` in `.env` and run `alembic upgrade head`. *(Blocks running the API, `/health`, and all database features.)*
2. **Set a real `JWT_SECRET_KEY`** in `.env` (at least 32 random characters). *(Blocks secure login tokens.)*
3. **Set the correct HePaid test settings in `.env`:**
   - `PAYMENT_PROVIDER=hepaid`
   - `HEPAID_BASE_URL=https://hepaid-be-dev-14573850302.europe-west1.run.app/v1`
   - `HEPAID_SECRET_KEY=<your hp_test_sk_... key>`
   - `HEPAID_WEBHOOK_SECRET=<your whsec_... secret from HePaid console>`
   *(Note: Wait for Stage 2 code fixes before running the HePaid smoke test, because `HePaidAdapter` still needs to be updated to match HePaid's real docs.)*
4. **Sign up for Dojah** (free sandbox) and put `DOJAH_APP_ID`, `DOJAH_SECRET_KEY`, and `DOJAH_WEBHOOK_SECRET` in `.env`. *(Blocks BVN/NIN + liveness KYC.)*
5. **Sign up for Paystack** (optional fallback if HePaid test mode cannot do virtual accounts or transfers) and keep `PAYSTACK_SECRET_KEY` (`sk_test_...`) ready.
6. **Deploy on Render** (free tier) using `render.yaml`, add your keys in the Render dashboard, and paste your live Render URL into HePaid (or Paystack) and Dojah webhook settings. *(Blocks live webhooks and submission URL.)*

---

## 1. PostgreSQL 19 on Windows (What We Found & How to Fix It)

**Audit findings:**
- Windows service `postgresql-x64-19` is **Running** (`Automatic`).
- Install folder: `C:\Program Files\PostgreSQL\19`.
- `C:\Program Files\PostgreSQL\19\bin\psql.exe` exists, **but `psql` is NOT on your Windows `PATH`**.
- PostgreSQL is listening on port **`5432`**.
- `psycopg[binary]` is **not** installed in `.venv` yet, and the `paysplit` database has not been created yet.

### Step A: Install the Python PostgreSQL Driver
In PowerShell inside your project folder:
```powershell
.\.venv\Scripts\python.exe -m pip install --default-timeout=120 "psycopg[binary]"
```
**Verify:** Run `.\.venv\Scripts\python.exe -c "import psycopg; print(psycopg.__version__)"`. It should print a version number (e.g. `3.3.10`).

### Step B: Add `psql` to PATH (Optional) or Use the Full Path
- **Option 1 (add to PATH permanently):** Press Windows Key → search **"Edit the system environment variables"** → click **Environment Variables** → under **User variables**, select **Path** → **Edit** → **New** → paste `C:\Program Files\PostgreSQL\19\bin` → **OK**, then open a new terminal.
- **Option 2 (use full path right away, no restart needed):** Run `psql.exe` directly as shown below.

### Step C: Create the `paysplit` Database
Run this in your own PowerShell terminal (`psql` will prompt you privately for your `postgres` password):
```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -p 5432 -c "\l"
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -p 5432 -c "CREATE DATABASE paysplit;"
```
*(If your PostgreSQL listens on a different port, replace `5432` with that port.)*

### Step D: Set `DATABASE_URL` in `.env`
Open `.env` and set:
```text
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/paysplit
```
**Important — URL-encode special characters in your password:**  
If your password has `@`, `#`, `/`, `:`, `%`, or `!`, replace them:
- `@` → `%40`, `#` → `%23`, `/` → `%2F`, `:` → `%3A`, `%` → `%25`, `!` → `%21`  
Example: `MyPass@123#` becomes `MyPass%40123%23`.

### Step E: Run Migrations and Verify Tables
Once `DATABASE_URL` is set in `.env`, run:
```powershell
.\.venv\Scripts\alembic.exe upgrade head
```
**Verify:** Check that all tables exist:
```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -p 5432 -d paysplit -c "\dt"
```
Expected result: 18 tables (`alembic_version`, `users`, `ledger_accounts`, `ledger_entries`, `wallets`, `beneficiaries`, `split_rules`, `transfers`, etc.).

---

## 2. Environment Variables & Provider Credentials Guide

> **Note on `.env` audit:** Checking `Settings()` reports `SET` for all fields because `.env.example` / `config.py` provide default strings or placeholders. Replace every placeholder (`replace-with-...`) with real values. You have already added `RESEND_API_KEY`; every other external key still needs to be set.

| Variable | Provider / Purpose | Where to Find It (Click-by-Click) | Feature Blocked Until Set |
| --- | --- | --- | --- |
| `DATABASE_URL` | Local PostgreSQL 19 or Render Postgres | Built from your local `postgres` password (above) or Render DB dashboard | Everything (API `/health`, migrations, all endpoints) |
| `JWT_SECRET_KEY` | Signs login access tokens | Generate locally: `.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"` | Secure auth tokens |
| `HEPAID_BASE_URL` | HePaid Test API base URL | Set to `https://hepaid-be-dev-14573850302.europe-west1.run.app/v1` (current `.env.example` value is wrong) | All HePaid API calls |
| `HEPAID_SECRET_KEY` | HePaid Test Secret Key (`hp_test_sk_...`) | HePaid Console (`https://hepaid-console-dev-14573850302.europe-west1.run.app`) → **Products** → pick your product → **API keys** → **Test** / **Secret** (or use the key from your role brief) | Virtual accounts, bank lookup, transfers |
| `HEPAID_WEBHOOK_SECRET` | HePaid Webhook Signing Secret (`whsec_...`) | HePaid Console → **Products** → your product → **Webhooks** → **Add endpoint** (shown once on creation) | Verifying `HePaid-Signature` on incoming webhooks |
| `PAYSTACK_SECRET_KEY` | Paystack Test Secret Key (`sk_test_...`) *(fallback)* | https://dashboard.paystack.com → toggle **Test Mode** (top-right) → **Settings** → **API Keys & Webhooks** → **Test Secret Key** | Only needed if `PAYMENT_PROVIDER=paystack` |
| `DOJAH_APP_ID`, `DOJAH_SECRET_KEY` | Dojah Nigeria KYC (BVN/NIN + liveness) | https://app.dojah.io → sign up free → **Configuration / API Keys** (Sandbox mode) → copy **App ID** and **Secret Key** | KYC verification (`POST /api/v1/kyc/start`) |
| `DOJAH_WEBHOOK_SECRET` | Dojah Webhook Secret | Set/copied when subscribing your sandbox webhook in Dojah (`POST /api/v1/webhook/subscribe`) | Verifying `x-dojah-signature` on KYC webhooks |
| `RESEND_API_KEY` | Resend Transactional Email *(already in `.env`)* | https://resend.com/api-keys (keep `EMAIL_FROM=PaySplit <onboarding@resend.dev>` for free testing) | Email verification, password reset, receipts/alerts |

*(Note: ZeptoMail SMTP is not used in this codebase; email uses Resend's REST API.)*

### What HePaid's Official Docs Do and Do Not State
From `https://hepaid-docs.tobee.dev`:
- **Confirmed:** Test base URL is `https://hepaid-be-dev-14573850302.europe-west1.run.app/v1`. Every write needs `Idempotency-Key`. Responses use `{ success, data, error }`, camelCase keys, and minor units (kobo). Transfers require calling `GET /v1/banks/resolve?currency=NGN&bankCode=...&accountNumber=...` first. Webhooks use `HePaid-Signature: t=<unix>,v1=<hex>` (HMAC-SHA256 over `"{t}." + raw_body` with `whsec_...`).
- **Not stated in docs (unconfirmed until live smoke test):**
  1. Whether NGN virtual accounts actually provision in test mode without gateway errors.
  2. How a virtual-account deposit is simulated (no `simulate-payin` endpoint is documented).
  3. How your test balance is funded for `POST /v1/transfers`.
  4. Whether test transfers actually settle (`transfer.succeeded`).

---

## 3. Webhooks (Public URL Setup)

External providers cannot send webhooks to `http://127.0.0.1:8000`. You need a public `https://` URL:
- **Option A (Render):** Deploy to Render (`https://<your-app>.onrender.com`).
- **Option B (Local tunnel):** Run `ngrok http 8000` or Cloudflare Tunnel (`cloudflared tunnel --url http://localhost:8000`) while testing locally.

Paste these URLs:
- **HePaid Console** → **Products** → your product → **Webhooks** → **Add endpoint** (Mode: **Test**):  
  `https://<your-domain>/api/v1/webhooks/payments/hepaid`
- **Paystack** (if using fallback) → **Settings** → **API Keys & Webhooks** → **Test Webhook URL**:  
  `https://<your-domain>/api/v1/webhooks/payments/paystack`
- **Dojah** → Sandbox webhook subscription (`service: "kyc_widget"`):  
  `https://<your-domain>/api/v1/webhooks/kyc/dojah`

---

## 4. Verification & Start-to-Finish Demo Flow

1. Start server: `.\.venv\Scripts\uvicorn.exe app.main:app --reload`
2. Open `http://127.0.0.1:8000/health` → expect `{"status":"ok","database":"ok",...}`.
3. Open `http://127.0.0.1:8000/docs` (or import `docs/postman_collection.json`).
4. **Demo flow:**
   - `POST /api/v1/auth/register` → check inbox for verification token → `POST /api/v1/auth/verify-email`.
   - `POST /api/v1/auth/login` → copy `access_token` → click **Authorize** in `/docs`.
   - `PATCH /api/v1/profile` (`country: "NG"`, phone) → `POST /api/v1/kyc/start` (BVN `22222222222` or NIN `70123456789`) → wait for Dojah webhook (`GET /api/v1/kyc/status` = `approved`).
   - `POST /api/v1/salary-account/provision` → get dedicated virtual account.
   - `POST /api/v1/wallets`, `POST /api/v1/beneficiaries`, `POST /api/v1/split-rules` (`activate: true`), `POST /api/v1/split-rules/preview`.
   - Simulate pay-in (or trigger `virtual_account.credited` / `charge.success` webhook) → split runs automatically.
   - `GET /api/v1/transfers`, `GET /api/v1/dashboard`, `GET /api/v1/transactions/{id}/receipt`, `GET /api/v1/statements/export.csv`.

---

## 5. Deployment & Deliverables Still To Do By Hand

1. **Merge & push** branches to GitHub (`git push origin main`).
2. **Deploy on Render:** https://dashboard.render.com → **New +** → **Blueprint** → select your repo (`render.yaml`). In **Environment**, fill in `JWT_SECRET_KEY`, `PAYMENT_PROVIDER`, `HEPAID_*` (or `PAYSTACK_SECRET_KEY`), `DOJAH_*`, and `RESEND_API_KEY`.
3. **Check deliverables:** `README.md` (add your live Render URL), `docs/openapi.json`, `docs/postman_collection.json`, `docs/tool_choice_writeup.md`.
4. **Record demo video:** 3–5 minutes showing the live Render API end-to-end.
5. **Final repo check:** Confirm `.env` and `docs/source/` are not committed, repo is accessible to reviewers, and submit repo URL, live API URL, and video link.
