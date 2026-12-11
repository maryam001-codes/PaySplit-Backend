from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.enums import IncomingCreditStatus, OutboundTransferStatus
from app.models.split import IncomingCredit, SplitExecution
from app.models.transfer import Transfer
from app.ports.email import EmailProvider
from app.ports.payment import PaymentProvider
from app.services.split_engine import SplitEngine
from app.services.transfer_service import TransferService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SafetyNetSummary:
    credits_processed: int
    transfers_reconciled: int
    errors: int


async def run_safety_net_cycle(
    *,
    db: Session,
    settings: Settings,
    payment_provider: PaymentProvider,
    email_provider: EmailProvider,
    stale_minutes: int = 5,
) -> SafetyNetSummary:
    """Recover confirmed-but-unsplit credits and reconcile stale pending transfers."""
    credits_processed = 0
    transfers_reconciled = 0
    errors = 0

    # 1. Confirmed incoming credits with no SplitExecution yet
    unsplit_credits = db.scalars(
        select(IncomingCredit)
        .outerjoin(SplitExecution, SplitExecution.incoming_credit_id == IncomingCredit.id)
        .where(
            IncomingCredit.status == IncomingCreditStatus.CONFIRMED,
            IncomingCredit.amount_kobo >= settings.min_split_amount_kobo,
            SplitExecution.id.is_(None),
        )
    ).all()

    engine = SplitEngine(db, payment_provider, email_provider)
    for credit in unsplit_credits:
        try:
            await engine.execute_for_credit(credit.id)
            credits_processed += 1
        except Exception as exc:  # pragma: no cover - defensive worker isolation
            errors += 1
            logger.error("Safety-net split failed", extra={"extra_data": {"credit_id": str(credit.id), "error": str(exc)}})

    # 2. Stale pending/retrying transfers
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)
    stale_transfers = db.scalars(
        select(Transfer).where(
            Transfer.status.in_([OutboundTransferStatus.PENDING, OutboundTransferStatus.RETRYING]),
            Transfer.updated_at <= cutoff,
        )
    ).all()

    transfer_svc = TransferService(db, payment_provider, email_provider)
    for tr in stale_transfers:
        try:
            await transfer_svc.reconcile_transfer(tr.id)
            transfers_reconciled += 1
        except Exception as exc:  # pragma: no cover - defensive worker isolation
            errors += 1
            logger.error("Safety-net reconcile failed", extra={"extra_data": {"transfer_id": str(tr.id), "error": str(exc)}})

    return SafetyNetSummary(
        credits_processed=credits_processed,
        transfers_reconciled=transfers_reconciled,
        errors=errors,
    )
