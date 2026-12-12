"""Runs the pay-cycle safety net on a timer and on demand.

Splits normally start the moment a salary pay-in webhook arrives. This runner
is the pay-cycle backstop: it splits confirmed credits that were never split
(for example after a crash) and reconciles stale pending transfers.

Double runs are prevented in three layers: a PostgreSQL advisory lock (one
runner at a time across instances), a row lock on each credit, and a unique
constraint on split_executions.incoming_credit_id.
"""

import asyncio
import logging

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.adapters.email.factory import get_email_provider
from app.adapters.payments.factory import get_payment_provider
from app.core.config import Settings
from app.workers.scheduler import SafetyNetSummary, run_safety_net_cycle

logger = logging.getLogger(__name__)

# Arbitrary constant identifying the PaySplit scheduler advisory lock.
SCHEDULER_LOCK_ID = 727_001


def _try_lock(db: Session) -> bool:
    if db.get_bind().dialect.name != "postgresql":
        return True
    return bool(db.execute(text("SELECT pg_try_advisory_lock(:id)"), {"id": SCHEDULER_LOCK_ID}).scalar())


def _unlock(db: Session) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": SCHEDULER_LOCK_ID})
        db.commit()


async def run_scheduler_once(db: Session, settings: Settings) -> SafetyNetSummary | None:
    """Run one cycle. Returns None when another runner holds the lock."""
    if not _try_lock(db):
        logger.info("Scheduler cycle skipped: another runner holds the lock")
        return None
    try:
        return await run_safety_net_cycle(
            db=db,
            settings=settings,
            payment_provider=get_payment_provider(settings),
            email_provider=get_email_provider(settings),
        )
    finally:
        _unlock(db)


async def scheduler_loop(settings: Settings, session_factory) -> None:
    """Background loop started by the app when SCHEDULER_INTERVAL_SECONDS > 0."""
    interval = settings.scheduler_interval_seconds
    while True:
        await asyncio.sleep(interval)
        try:
            with session_factory() as db:
                summary = await run_scheduler_once(db, settings)
            if summary is not None:
                logger.info(
                    "Scheduler cycle finished",
                    extra={"extra_data": {
                        "credits_processed": summary.credits_processed,
                        "transfers_reconciled": summary.transfers_reconciled,
                        "errors": summary.errors,
                    }},
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # keep the loop alive; one bad cycle must not stop scheduling
            logger.error("Scheduler cycle failed", extra={"extra_data": {"error_type": type(exc).__name__}})
