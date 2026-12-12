# PaySplit Backend — Manual Setup Guide

This guide gives you plain, step-by-step instructions to connect PostgreSQL 19 on Windows, set up `.env`, get your provider keys, configure webhooks, test the app end-to-end, and deploy to Render.

---

## Do These First (In Order)

1. **Set the database URL for the environment you are using.** Local development uses your local PostgreSQL database; Render uses the linked database's Internal Database URL. Then run `alembic upgrade head`. *(Blocks the API and all database features.)*
2. **Set a strong `JWT_SECRET_KEY`.** Render can generate one for you; use a different local value. *(Blocks secure auth tokens.)*
3. **Use Paystack Test Mode for the current end-to-end sandbox path:** set `PAYMENT_PROVIDER=paystack` and use a test secret key. HePaid's adapter follows its docs, but its test account/deposit flow is not confirmed, and Nigerian virtual accounts require BVN/NIN.
4. **Set provider credentials only when testing those features.** Dojah keys enable KYC. Email uses ZeptoMail SMTP (`EMAIL_PROVIDER=smtp` plus the five `SMTP_*` values); Resend is the alternative. Missing optional provider keys should not prevent the API from booting.
5. **Deploy on Render** with `render.yaml`, then set the variables listed in the Render dashboard section below.

---

## 1. PostgreSQL 19 on Windows (What We Found & How to Fix It)

**Audit findings (first audit; the driver is now installed through `requirements.txt` and the database has since been created):**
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

> A `SET` status only means a value is present; it does not prove that a provider accepts the key. Never share secret values in chat or screenshots. Replace example placeholders with sandbox values in your local `.env` or the Render dashboard only.

| Variable | Provider / Purpose | Where to Find It (Click-by-Click) | Feature Blocked Until Set |
| --- | --- | --- | --- |
| `DATABASE_URL` | Local PostgreSQL 19 or Render Postgres | Built from your local `postgres` password (above) or Render DB dashboard | Everything (API `/health`, migrations, all endpoints) |
| `JWT_SECRET_KEY` | Signs login access tokens | Generate locally: `.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"` | Secure auth tokens |
| `HEPAID_BASE_URL` | HePaid Test API base URL | Set to `https://hepaid-be-dev-14573850302.europe-west1.run.app/v1` | HePaid API calls |
| `HEPAID_SECRET_KEY` | HePaid Test Secret Key (`hp_test_sk_...`) | HePaid Console (`https://hepaid-console-dev-14573850302.europe-west1.run.app`) → **Products** → pick your product → **API keys** → **Test** / **Secret** (or use the key from your role brief) | Virtual accounts, bank lookup, transfers |
| `HEPAID_WEBHOOK_SECRET` | HePaid Webhook Signing Secret (`whsec_...`) | HePaid Console → **Products** → your product → **Webhooks** → **Add endpoint** (shown once on creation) | Verifying `HePaid-Signature` on incoming webhooks |
| `PAYSTACK_SECRET_KEY` | Paystack Test Secret Key (`sk_test_...`) | https://dashboard.paystack.com → toggle **Test Mode** (top-right) → **Settings** → **API Keys & Webhooks** → **Test Secret Key** | Payment test flow when `PAYMENT_PROVIDER=paystack` |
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

## 3. Render Deployment Settings

The Blueprint uses Frankfurt for both the free web service and its PostgreSQL database.

1. Open Render Dashboard → select **PaySplit-Backend** → **Settings** → **Build & Deploy**.
2. Set **Build Command** to `pip install -r requirements.txt`.
3. Set **Start Command** to `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
4. Set **Health Check Path** to `/health`.
5. Confirm Python is `3.12.10` (`PYTHON_VERSION` in the Blueprint).
6. Under **Environment**, make sure `DATABASE_URL` uses the linked database's **Internal Database URL**. Make `JWT_SECRET_KEY` a new generated value, different from local.
7. Keep `PAYMENT_PROVIDER=paystack` and use Paystack Test Mode. Set `PAYSTACK_SECRET_KEY` in Render. Add `DOJAH_APP_ID`, `DOJAH_SECRET_KEY` and `DOJAH_WEBHOOK_SECRET`. Add `EMAIL_PROVIDER=smtp`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `SMTP_FROM` for email. Add `SCHEDULER_INTERVAL_SECONDS=300` and a random `SCHEDULER_TOKEN`.
8. Save changes. Open **Events** → **Manual Deploy** → **Deploy latest commit**. Watch the build/runtime logs. The migration must finish before Uvicorn starts.

`DATABASE_URL` and `JWT_SECRET_KEY` are required for production boot. Render links/generates them automatically in the Blueprint. The app normalizes `postgres://` and `postgresql://` to psycopg 3. An `sslmode` already in the URL is kept. Otherwise it uses `sslmode=require` for external `*.render.com` hosts and `sslmode=prefer` inside Render (TLS when the server offers it). Prefer the Internal Database URL; Render documents it for services in the same region.

## 4. Webhooks (Public URL Setup)

External providers cannot send webhooks to `http://127.0.0.1:8000`. You need a public `https://` URL:
- **Option A (Render):** Deploy to Render (`https://<your-app>.onrender.com`).
- **Option B (Local tunnel):** Run `ngrok http 8000` or Cloudflare Tunnel (`cloudflared tunnel --url http://localhost:8000`) while testing locally.

Paste these URLs:
- **Paystack** (the live provider; Test Mode on) → **Settings** → **API Keys & Webhooks** → **Test Webhook URL**:  
  `https://<your-domain>/api/v1/webhooks/payments/paystack`
- **HePaid** (only if you switch `PAYMENT_PROVIDER=hepaid`) → Console → **Products** → your product → **Webhooks** → **Add endpoint** (Mode: **Test**):  
  `https://<your-domain>/api/v1/webhooks/payments/hepaid`
- **Dojah** → Sandbox webhook subscription (`service: "kyc_widget"`):  
  `https://<your-domain>/api/v1/webhooks/kyc/dojah`

---

## 5. Verification & Start-to-Finish Demo Flow

1. Install development/test dependencies: `python -m pip install -r requirements-dev.txt`.
2. Start server: `.\.venv\Scripts\uvicorn.exe app.main:app --reload`
3. Open `http://127.0.0.1:8000/health` → expect `{"status":"ok","database":"ok",...}` when the configured database is reachable.
4. Open `http://127.0.0.1:8000/docs` (or import `docs/postman_collection.json`).
5. **Demo flow:**
   - `POST /api/v1/auth/register` → check inbox for verification token → `POST /api/v1/auth/verify-email`.
   - `POST /api/v1/auth/login` → copy `access_token` → click **Authorize** in `/docs`.
   - `PATCH /api/v1/profile` (`country: "NG"`, phone) → `POST /api/v1/kyc/start` (BVN `22222222222` or NIN `70123456789`) → wait for Dojah webhook (`GET /api/v1/kyc/status` = `approved`).
   - `POST /api/v1/salary-account/provision` → get dedicated virtual account.
   - `POST /api/v1/wallets`, `POST /api/v1/beneficiaries`, `POST /api/v1/split-rules` (`activate: true`), `POST /api/v1/split-rules/preview`.
   - Simulate pay-in (or trigger `virtual_account.credited` / `charge.success` webhook) → split runs automatically.
   - `GET /api/v1/transfers`, `GET /api/v1/dashboard`, `GET /api/v1/transactions/{id}/receipt`, `GET /api/v1/statements/export.csv`.

---

## 6. Deployment & Deliverables Still To Do By Hand

The service is live at https://paysplit-backend-viej.onrender.com. Remaining manual steps:
1. Ask Paystack support to enable **Dedicated NUBAN (dedicated virtual accounts)** in test mode. Until then, provisioning returns 502 "Dedicated NUBAN is not available for your business".
2. Set the Paystack Test Webhook URL as shown above.
3. Add the SMTP variables on Render if they are not set yet, then redeploy.
4. Optional: add a free cron job (for example cron-job.org) calling `POST /api/v1/internal/scheduler/run` with the header `X-Scheduler-Token`.
5. Record the 3–5 minute demo using [demo-script.md](demo-script.md).
