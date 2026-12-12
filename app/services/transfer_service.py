from datetime import datetime, timezone
import logging
import uuid

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.destination import Beneficiary
from app.models.enums import (
    LedgerAccountType,
    LedgerDirection,
    LedgerTxType,
    OutboundTransferStatus,
    SplitExecutionStatus,
    SplitItemStatus,
)
from app.models.split import SplitExecution, SplitExecutionItem
from app.models.transfer import Transfer
from app.models.user import User
from app.ports.email import EmailProvider, EmailProviderError
from app.ports.payment import (
    NormalizedPaymentEvent,
    PaymentEventType,
    PaymentProvider,
    PaymentProviderError,
    TransferRecipient,
    TransferStatus,
)
from app.schemas.transfer import TransferResponse
from app.services.audit_service import AuditService
from app.services.ledger_service import LedgerService, PostingLine

from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)


def _to_response(t: Transfer) -> TransferResponse:
    return TransferResponse(
        id=t.id,
        beneficiary_id=t.beneficiary_id,
        split_execution_item_id=t.split_execution_item_id,
        provider=t.provider,
        provider_reference=t.provider_reference,
        idempotency_key=t.idempotency_key,
        amount_kobo=t.amount_kobo,
        currency=t.currency,
        status=t.status,
        retry_count=t.retry_count,
        failure_reason=t.failure_reason,
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


class TransferService:
    """Manages outbound transfer settlement, reversal, reconciliation, and safe retries."""

    def __init__(self, db: Session, payment_provider: PaymentProvider, email_provider: EmailProvider) -> None:
        self._db = db
        self._payment = payment_provider
        self._email = email_provider
        self._ledger = LedgerService(db)
        self._audit = AuditService(db)

    def _get_owned_transfer(self, user: User, transfer_id: uuid.UUID) -> Transfer:
        t = self._db.scalar(
            select(Transfer).where(Transfer.id == transfer_id, Transfer.user_id == user.id)
        )
        if t is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transfer not found.")
        return t

    def list_transfers(self, user: User) -> list[TransferResponse]:
        rows = self._db.scalars(
            select(Transfer).where(Transfer.user_id == user.id).order_by(Transfer.created_at.desc())
        ).all()
        return [_to_response(r) for r in rows]

    def get_transfer(self, user: User, transfer_id: uuid.UUID) -> TransferResponse:
        return _to_response(self._get_owned_transfer(user, transfer_id))

    def _recompute_execution_status(self, execution_id: uuid.UUID) -> None:
        execution = self._db.get(SplitExecution, execution_id)
        if execution is None:
            return
        items = self._db.scalars(
            select(SplitExecutionItem).where(SplitExecutionItem.split_execution_id == execution_id)
        ).all()
        if not items:
            execution.status = SplitExecutionStatus.SUCCESSFUL
            execution.completed_at = datetime.now(timezone.utc)
            return
        statuses = {i.status for i in items}
        if SplitItemStatus.PENDING in statuses:
            execution.status = SplitExecutionStatus.PENDING
            return
        if statuses == {SplitItemStatus.SUCCESS}:
            execution.status = SplitExecutionStatus.SUCCESSFUL
        elif SplitItemStatus.SUCCESS in statuses:
            execution.status = SplitExecutionStatus.PARTIALLY_COMPLETED
        else:
            execution.status = SplitExecutionStatus.FAILED
        execution.completed_at = datetime.now(timezone.utc)

    async def apply_transfer_outcome(
        self,
        transfer: Transfer,
        outcome: TransferStatus,
        *,
        failure_reason: str | None = None,
    ) -> Transfer:
        """Apply a finalized provider outcome monotonically (never regress SUCCESS/FAILED)."""
        if transfer.status in {OutboundTransferStatus.SUCCESS, OutboundTransferStatus.FAILED}:
            return transfer

        user = self._db.get(User, transfer.user_id)
        payout_clearing = self._ledger.get_or_create_system_account(LedgerAccountType.SYSTEM_PAYOUT_CLEARING)
        external_settled = self._ledger.get_or_create_system_account(LedgerAccountType.SYSTEM_EXTERNAL_SETTLED)

        if outcome == TransferStatus.SUCCESS:
            settle_tx = self._ledger.post_transaction(
                reference=f"STL-{uuid.uuid4().hex[:10].upper()}",
                tx_type=LedgerTxType.PAYOUT_SETTLE,
                idempotency_key=f"settle:{transfer.idempotency_key}",
                description=f"Settle outbound transfer {transfer.idempotency_key}",
                lines=[
                    PostingLine(payout_clearing.id, LedgerDirection.DEBIT, transfer.amount_kobo),
                    PostingLine(external_settled.id, LedgerDirection.CREDIT, transfer.amount_kobo),
                ],
            )
            transfer.settlement_ledger_tx_id = settle_tx.id
            transfer.status = OutboundTransferStatus.SUCCESS
            transfer.failure_reason = None

            if transfer.split_execution_item_id:
                item = self._db.get(SplitExecutionItem, transfer.split_execution_item_id)
                if item is not None:
                    item.status = SplitItemStatus.SUCCESS
                    self._recompute_execution_status(item.split_execution_id)

            self._db.commit()
            if user is not None:
                await self._notify(
                    to=user.email,
                    subject="PaySplit Disbursement Receipt",
                    html_body=f"<p>Transfer of <b>{transfer.amount_kobo}</b> kobo succeeded (ref: {transfer.idempotency_key}).</p>",
                    idempotency_key=f"transfer-receipt-{transfer.id}",
                )
            return transfer

        if outcome == TransferStatus.FAILED:
            collection_acct = self._ledger.get_or_create_collection_account(transfer.user_id)
            rev_tx = self._ledger.post_transaction(
                reference=f"REV-{uuid.uuid4().hex[:10].upper()}",
                tx_type=LedgerTxType.PAYOUT_REVERSAL,
                idempotency_key=f"reverse:{transfer.idempotency_key}",
                description=f"Reverse failed transfer {transfer.idempotency_key}",
                lines=[
                    PostingLine(payout_clearing.id, LedgerDirection.DEBIT, transfer.amount_kobo),
                    PostingLine(collection_acct.id, LedgerDirection.CREDIT, transfer.amount_kobo),
                ],
            )
            transfer.reversal_ledger_tx_id = rev_tx.id
            transfer.status = OutboundTransferStatus.FAILED
            transfer.failure_reason = failure_reason or "Transfer failed at provider"

            if transfer.split_execution_item_id:
                item = self._db.get(SplitExecutionItem, transfer.split_execution_item_id)
                if item is not None:
                    item.status = SplitItemStatus.FAILED
                    item.allocated_amount_kobo = 0
                    item.skip_or_fail_reason = transfer.failure_reason
                    execution = self._db.get(SplitExecution, item.split_execution_id)
                    if execution is not None:
                        execution.total_allocated_kobo = max(0, execution.total_allocated_kobo - transfer.amount_kobo)
                        execution.remainder_kobo += transfer.amount_kobo
                    self._recompute_execution_status(item.split_execution_id)

            self._db.commit()
            if user is not None:
                NotificationService(self._db).notify(
                    user.id,
                    type="transfer.failed",
                    title="Transfer failed",
                    body=f"A transfer of {transfer.amount_kobo} kobo failed and was returned to your salary account.",
                )
                await self._notify(
                    to=user.email,
                    subject="PaySplit Transfer Failed",
                    html_body=f"<p>Transfer of <b>{transfer.amount_kobo}</b> kobo failed and was returned to your salary account.</p>",
                    idempotency_key=f"transfer-failed-{transfer.id}",
                )
            return transfer

        return transfer

    async def _notify(self, *, to: str, subject: str, html_body: str, idempotency_key: str) -> None:
        try:
            await self._email.send_email(
                to=to, subject=subject, html_body=html_body, idempotency_key=idempotency_key
            )
        except EmailProviderError as exc:
            logger.warning("Transfer notification email failed", extra={"extra_data": {"reason": str(exc)}})

    async def handle_transfer_webhook(self, event: NormalizedPaymentEvent) -> dict[str, str]:
        ref = event.provider_tx_ref
        if not ref:
            return {"status": "ignored_missing_reference"}

        transfer = self._db.scalar(
            select(Transfer)
            .where(or_(Transfer.provider_reference == ref, Transfer.idempotency_key == ref))
            .with_for_update()
        )
        if transfer is None:
            return {"status": "ignored_unknown_transfer"}

        if transfer.status in {OutboundTransferStatus.SUCCESS, OutboundTransferStatus.FAILED}:
            return {"status": "already_finalized", "transfer_status": transfer.status.value}

        outcome = TransferStatus.SUCCESS if event.event_type == PaymentEventType.TRANSFER_SUCCESS else TransferStatus.FAILED
        await self.apply_transfer_outcome(transfer, outcome, failure_reason=event.failure_reason)
        self._audit.log(
            action="transfer.webhook_reconciled",
            resource_type="transfer",
            actor_user_id=transfer.user_id,
            resource_id=transfer.id,
            details={"status": transfer.status.value},
        )
        self._db.commit()
        return {"status": "processed", "transfer_status": transfer.status.value}

    async def reconcile_transfer(self, transfer_id: uuid.UUID) -> TransferResponse:
        transfer = self._db.scalar(select(Transfer).where(Transfer.id == transfer_id).with_for_update())
        if transfer is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transfer not found.")
        if transfer.status in {OutboundTransferStatus.SUCCESS, OutboundTransferStatus.FAILED}:
            return _to_response(transfer)

        ref = transfer.provider_reference or transfer.idempotency_key
        try:
            remote = await self._payment.get_transfer_status(provider_reference=ref)
        except PaymentProviderError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        await self.apply_transfer_outcome(transfer, remote.status, failure_reason=remote.failure_reason)
        self._audit.log(
            action="transfer.reconciled",
            resource_type="transfer",
            actor_user_id=transfer.user_id,
            resource_id=transfer.id,
            details={"status": transfer.status.value},
        )
        self._db.commit()
        self._db.refresh(transfer)
        return _to_response(transfer)

    async def retry_transfer(self, user: User, transfer_id: uuid.UUID) -> TransferResponse:
        transfer = self._get_owned_transfer(user, transfer_id)
        # Always reconcile with the provider before any retry.
        reconciled = await self.reconcile_transfer(transfer.id)
        if reconciled.status in {OutboundTransferStatus.SUCCESS, OutboundTransferStatus.FAILED}:
            return reconciled

        beneficiary = self._db.get(Beneficiary, transfer.beneficiary_id)
        if beneficiary is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Beneficiary not found.")

        transfer.status = OutboundTransferStatus.RETRYING
        transfer.retry_count += 1
        self._db.commit()

        try:
            res = await self._payment.initiate_transfer(
                amount_kobo=transfer.amount_kobo,
                recipient=TransferRecipient(
                    name=beneficiary.account_name,
                    bank_code=beneficiary.bank_code,
                    account_number=beneficiary.account_number,
                ),
                idempotency_key=transfer.idempotency_key,
                narration=beneficiary.narration or "PaySplit retry",
            )
            transfer.provider_reference = res.provider_reference
            await self.apply_transfer_outcome(transfer, res.status, failure_reason=res.failure_reason)
        except PaymentProviderError as exc:
            transfer.failure_reason = str(exc)

        self._audit.log(
            action="transfer.retried",
            resource_type="transfer",
            actor_user_id=user.id,
            resource_id=transfer.id,
            details={"retry_count": transfer.retry_count, "status": transfer.status.value},
        )
        self._db.commit()
        self._db.refresh(transfer)
        return _to_response(transfer)
