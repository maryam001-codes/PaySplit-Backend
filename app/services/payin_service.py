from datetime import datetime, timezone
from typing import Any
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.enums import IncomingCreditStatus, LedgerAccountType, LedgerDirection, LedgerTxType
from app.models.kyc import VirtualAccount
from app.models.split import IncomingCredit
from app.models.transfer import WebhookEvent
from app.ports.email import EmailProvider
from app.ports.payment import PaymentEventType, PaymentProvider
from app.services.audit_service import AuditService
from app.services.ledger_service import LedgerService, PostingLine
from app.services.split_engine import SplitEngine
from app.services.transfer_service import TransferService


class PayInService:
    """Processes verified payment provider webhooks and credits salary collection accounts."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        payment_provider: PaymentProvider,
        email_provider: EmailProvider,
    ) -> None:
        self._db = db
        self._settings = settings
        self._payment = payment_provider
        self._email = email_provider
        self._ledger = LedgerService(db)
        self._audit = AuditService(db)

    async def handle_payment_webhook(
        self,
        *,
        provider_name: str,
        headers: dict[str, str],
        raw_body: bytes,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if provider_name.lower() != self._payment.provider_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Mismatched payment provider.")

        if not self._payment.verify_webhook(headers=headers, raw_body=raw_body):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid payment webhook signature.")

        event = self._payment.parse_webhook(payload=payload)
        if not event.event_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payment webhook event ID is required.")
        existing_evt = self._db.scalar(
            select(WebhookEvent).where(
                WebhookEvent.provider == event.provider,
                WebhookEvent.event_id == event.event_id,
            )
        )
        if existing_evt is not None:
            return {"status": "already_processed"}

        webhook_row = WebhookEvent(
            provider=event.provider,
            event_id=event.event_id,
            event_type=event.event_type.value,
            signature_valid=True,
            payload_json=event.raw_summary,
        )
        self._db.add(webhook_row)
        self._db.flush()

        if event.event_type in {PaymentEventType.TRANSFER_SUCCESS, PaymentEventType.TRANSFER_FAILED}:
            transfer_svc = TransferService(self._db, self._payment, self._email)
            result = await transfer_svc.handle_transfer_webhook(event)
            webhook_row.processed_at = datetime.now(timezone.utc)
            self._db.commit()
            return result

        if event.event_type != PaymentEventType.PAYIN_CONFIRMED:
            webhook_row.processed_at = datetime.now(timezone.utc)
            self._db.commit()
            return {"status": "ignored_event_type", "event_type": event.event_type.value}

        if not event.account_number or not event.provider_tx_ref or not event.amount_kobo or event.amount_kobo <= 0:
            webhook_row.processing_error = "Missing account_number, provider_tx_ref, or positive amount_kobo."
            self._db.commit()
            return {"status": "ignored_incomplete_payload"}

        va = self._db.scalar(select(VirtualAccount).where(VirtualAccount.account_number == event.account_number))
        if va is None:
            webhook_row.processing_error = "Virtual account not found."
            self._db.commit()
            return {"status": "ignored_unknown_account"}

        existing_credit = self._db.scalar(
            select(IncomingCredit).where(
                IncomingCredit.provider == event.provider,
                IncomingCredit.provider_tx_ref == event.provider_tx_ref,
            )
        )
        if existing_credit is not None:
            webhook_row.processed_at = datetime.now(timezone.utc)
            self._db.commit()
            return {"status": "already_credited"}

        payin_clearing = self._ledger.get_or_create_system_account(LedgerAccountType.SYSTEM_PAYIN_CLEARING)
        collection_acct = self._ledger.get_or_create_collection_account(va.user_id)
        ledger_tx = self._ledger.post_transaction(
            reference=f"PAYIN-{uuid.uuid4().hex[:10].upper()}",
            tx_type=LedgerTxType.SALARY_PAYIN,
            idempotency_key=f"payin:{event.provider}:{event.provider_tx_ref}",
            description=f"Incoming salary pay-in ({event.provider_tx_ref})",
            lines=[
                PostingLine(payin_clearing.id, LedgerDirection.DEBIT, event.amount_kobo),
                PostingLine(collection_acct.id, LedgerDirection.CREDIT, event.amount_kobo),
            ],
        )

        credit = IncomingCredit(
            user_id=va.user_id,
            virtual_account_id=va.id,
            provider=event.provider,
            provider_tx_ref=event.provider_tx_ref,
            amount_kobo=event.amount_kobo,
            currency=event.currency,
            status=IncomingCreditStatus.CONFIRMED,
            ledger_transaction_id=ledger_tx.id,
            confirmed_at=datetime.now(timezone.utc),
        )
        self._db.add(credit)
        webhook_row.processed_at = datetime.now(timezone.utc)
        self._audit.log(
            action="payin.confirmed",
            resource_type="incoming_credit",
            actor_user_id=va.user_id,
            details={"provider": event.provider, "amount_kobo": event.amount_kobo},
        )
        self._db.commit()
        self._db.refresh(credit)

        if credit.amount_kobo < self._settings.min_split_amount_kobo:
            return {"status": "credited_below_min_split", "incoming_credit_id": str(credit.id)}

        engine = SplitEngine(self._db, self._payment, self._email)
        execution = await engine.execute_for_credit(credit.id)
        return {
            "status": "split_executed",
            "incoming_credit_id": str(credit.id),
            "split_execution_id": str(execution.id),
            "execution_status": execution.status.value,
        }
