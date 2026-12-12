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
        version="0.1.0",
        description="API for automated salary splitting, double-entry ledger, and payouts.",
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
