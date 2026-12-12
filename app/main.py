import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.api.health import router as health_router
from app.api.v1.accounts import router as accounts_router
from app.api.v1.auth import router as auth_router
from app.api.v1.beneficiaries import router as beneficiaries_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.internal import router as internal_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.profile import router as profile_router
from app.api.v1.rules import router as rules_router
from app.api.v1.sandbox import router as sandbox_router
from app.api.v1.splits import router as splits_router
from app.api.v1.transactions import router as transactions_router
from app.api.v1.transfers import router as transfers_router
from app.api.v1.wallets import router as wallets_router
from app.api.v1.webhooks import router as webhooks_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_session_factory
from app.workers.runner import scheduler_loop


API_VERSION = "1.0.0"

API_DESCRIPTION = """
PaySplit automatically splits a salary. Each user gets a dedicated **collection account**. When salary
arrives, their **split rules** send fixed amounts or percentages to savings **wallets** or to external
**beneficiaries** (bank transfers). Any remainder stays in the collection account.

### How to try it
1. `POST /api/v1/auth/register`, then confirm the emailed token with `POST /api/v1/auth/verify-email`.
2. `POST /api/v1/auth/login`, copy `access_token`, click **Authorize** and paste it.
3. Create wallets, beneficiaries and split rules, then use `POST /api/v1/split-rules/preview`.
4. Money actions (collection account, run now, transfers) need approved KYC (`POST /api/v1/kyc/start`).

### Access levels
- **Public:** register, login, refresh, password reset, health.
- **Verified email:** profile, wallets, beneficiaries, rules, history, notifications.
- **KYC approved:** provision the collection account, run a split, retry or reconcile transfers,
  move wallet funds back.
- **Signed webhooks:** provider callbacks, verified by signature.

### Money rules
- Amounts are integer **kobo** (100 kobo = ₦1). Percentages are basis points (10,000 = 100%).
- Rules run in ascending priority. Percentages use the original salary and round down to the kobo.
- A rule that can't be fully funded is skipped, and its requested and available amounts are recorded.
- Every movement is a balanced, immutable double-entry ledger posting.
- Each transfer has an idempotency key, so a retry never pays twice.

Errors return `{"detail": "..."}`. Auth and money endpoints are rate-limited (HTTP 429).
"""

OPENAPI_TAGS = [
    {"name": "health", "description": "Service liveness and database check."},
    {"name": "auth", "description": "Registration, email verification, login, token refresh and password reset."},
    {"name": "profile-kyc", "description": "Profile, personal data export and identity verification (BVN/NIN)."},
    {"name": "dashboard", "description": "Balances, recent activity and KYC status in one call."},
    {"name": "salary-account", "description": "Dedicated collection account and expected salary day."},
    {"name": "wallets", "description": "Internal savings wallets; balances come from the ledger."},
    {"name": "beneficiaries", "description": "External bank accounts, with names checked with the provider."},
    {"name": "split-rules", "description": "Fixed or percentage rules with priorities, plus preview."},
    {"name": "splits", "description": "Split execution history and manual run now."},
    {"name": "transfers", "description": "Outbound payouts, reconciliation and safe retry."},
    {"name": "transactions-statements", "description": "Transaction history, receipts and CSV statements."},
    {"name": "notifications", "description": "In-app notifications."},
    {"name": "webhooks", "description": "Signed callbacks from the payment and KYC providers."},
    {"name": "internal", "description": "Scheduler trigger, protected by the X-Scheduler-Token header."},
    {"name": "sandbox", "description": "Local development helper; disabled in production."},
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    task = None
    if settings.scheduler_interval_seconds > 0:
        task = asyncio.create_task(scheduler_loop(settings, get_session_factory()))
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version=API_VERSION,
        description=API_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(profile_router)
    app.include_router(dashboard_router)
    app.include_router(accounts_router)
    app.include_router(wallets_router)
    app.include_router(beneficiaries_router)
    app.include_router(rules_router)
    app.include_router(splits_router)
    app.include_router(transfers_router)
    app.include_router(transactions_router)
    app.include_router(sandbox_router)
    app.include_router(webhooks_router)
    app.include_router(notifications_router)
    app.include_router(internal_router)
    return app


app = create_app()
