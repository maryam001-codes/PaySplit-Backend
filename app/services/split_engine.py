from datetime import datetime, timezone
import logging
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.destination import Beneficiary
from app.models.enums import (
    DestinationType,
    IncomingCreditStatus,
    LedgerAccountType,
    LedgerDirection,
    LedgerTxType,
    OutboundTransferStatus,
    SplitExecutionStatus,
    SplitItemStatus,
    SplitRuleStatus,
    SplitTriggerType,
)
from app.models.ledger import LedgerAccount
from app.models.split import IncomingCredit, SplitExecution, SplitExecutionItem, SplitRule
from app.models.transfer import Transfer
from app.models.user import KycTierLimit, User
from app.ports.email import EmailProvider, EmailProviderError
from app.ports.payment import PaymentProvider, PaymentProviderError, TransferRecipient, TransferStatus
from app.schemas.split import SplitExecutionItemResponse, SplitExecutionResponse
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.services.ledger_service import LedgerService, PostingLine
from app.services.split_math import RuleInput, simulate_split_plan

logger = logging.getLogger(__name__)


def _to_response(execution: SplitExecution, items: list[SplitExecutionItem]) -> SplitExecutionResponse:
    return SplitExecutionResponse(
        id=execution.id,
        incoming_credit_id=execution.incoming_credit_id,
        trigger_type=execution.trigger_type,
        source_amount_kobo=execution.source_amount_kobo,
        total_allocated_kobo=execution.total_allocated_kobo,
        remainder_kobo=execution.remainder_kobo,
        status=execution.status,
        created_at=execution.created_at,
        completed_at=execution.completed_at,
        items=[
            SplitExecutionItemResponse(
                id=i.id,
                split_rule_id=i.split_rule_id,
                destination_type=i.destination_type,
                wallet_id=i.wallet_id,
                beneficiary_id=i.beneficiary_id,
                priority_snapshot=i.priority_snapshot,
                allocation_method_snapshot=i.allocation_method_snapshot,
                requested_amount_kobo=i.requested_amount_kobo,
                available_amount_kobo=i.available_amount_kobo,
                allocated_amount_kobo=i.allocated_amount_kobo,
                status=i.status,
                skip_or_fail_reason=i.skip_or_fail_reason,
            )
            for i in items
        ],
    )


class SplitEngine:
    """Deterministic salary split execution engine."""

    def __init__(self, db: Session, payment_provider: PaymentProvider, email_provider: EmailProvider) -> None:
        self._db = db
        self._payment = payment_provider
        self._email = email_provider
        self._ledger = LedgerService(db)
        self._audit = AuditService(db)

    def _today_outbound_kobo(self, user_id: uuid.UUID) -> int:
        start_of_day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        total = self._db.scalar(
            select(func.coalesce(func.sum(Transfer.amount_kobo), 0)).where(
                Transfer.user_id == user_id,
                Transfer.created_at >= start_of_day,
                Transfer.status.in_([OutboundTransferStatus.PENDING, OutboundTransferStatus.RETRYING, OutboundTransferStatus.SUCCESS]),
            )
        )
        return int(total or 0)

    def _get_wallet_ledger_account(self, user_id: uuid.UUID, wallet_id: uuid.UUID) -> LedgerAccount:
        acct = self._db.scalar(select(LedgerAccount).where(LedgerAccount.wallet_id == wallet_id))
        if acct is None:
            acct = LedgerAccount(
                user_id=user_id,
                account_type=LedgerAccountType.USER_WALLET,
                wallet_id=wallet_id,
                currency="NGN",
            )
            self._db.add(acct)
            self._db.flush()
        return acct

    async def _run_plan(
        self,
        *,
        user: User,
        collection_acct: LedgerAccount,
        trigger_type: SplitTriggerType,
        source_amount_kobo: int,
        available_kobo: int,
        incoming_credit_id: uuid.UUID | None,
        ip_address: str | None = None,
    ) -> SplitExecutionResponse:
        active_rules = self._db.scalars(
            select(SplitRule).where(
                SplitRule.user_id == user.id,
                SplitRule.deleted_at.is_(None),
                SplitRule.status == SplitRuleStatus.ACTIVE,
            )
        ).all()

        rule_inputs = [
            RuleInput(
                rule_id=r.id,
                name=r.name,
                destination_type=r.destination_type,
                wallet_id=r.wallet_id,
                beneficiary_id=r.beneficiary_id,
                allocation_method=r.allocation_method,
                amount_kobo=r.amount_kobo,
                percentage_bps=r.percentage_bps,
                priority=r.priority,
                created_at=r.created_at,
            )
            for r in active_rules
        ]
        plan = simulate_split_plan(
            rules=rule_inputs,
            source_amount_kobo=source_amount_kobo,
            available_kobo=available_kobo,
        )

        execution = SplitExecution(
            user_id=user.id,
            incoming_credit_id=incoming_credit_id,
            trigger_type=trigger_type,
            source_amount_kobo=source_amount_kobo,
            total_allocated_kobo=0,
            remainder_kobo=available_kobo,
            status=SplitExecutionStatus.PENDING,
        )
        self._db.add(execution)
        self._db.flush()

        tier_limit = self._db.get(KycTierLimit, user.kyc_tier)
        daily_used = self._today_outbound_kobo(user.id)
        payout_clearing = self._ledger.get_or_create_system_account(LedgerAccountType.SYSTEM_PAYOUT_CLEARING)
        external_settled = self._ledger.get_or_create_system_account(LedgerAccountType.SYSTEM_EXTERNAL_SETTLED)

        items: list[SplitExecutionItem] = []
        pending_dispatches: list[tuple[SplitExecutionItem, Transfer, Beneficiary, str]] = []
        actual_allocated = 0
        remaining_kobo = available_kobo

        for planned in plan.items:
            rule = planned.rule
            if planned.skipped_insufficient_funds or planned.requested_amount_kobo > remaining_kobo:
                item = SplitExecutionItem(
                    split_execution_id=execution.id,
                    split_rule_id=rule.rule_id,
                    destination_type=rule.destination_type,
                    wallet_id=rule.wallet_id,
                    beneficiary_id=rule.beneficiary_id,
                    priority_snapshot=rule.priority,
                    allocation_method_snapshot=rule.allocation_method.value,
                    requested_amount_kobo=planned.requested_amount_kobo,
                    available_amount_kobo=remaining_kobo,
                    allocated_amount_kobo=0,
                    status=SplitItemStatus.SKIPPED_INSUFFICIENT_FUNDS,
                    skip_or_fail_reason="Insufficient funds",
                )
                self._db.add(item)
                items.append(item)
                continue

            if rule.destination_type == DestinationType.WALLET and rule.wallet_id is not None:
                wallet_acct = self._get_wallet_ledger_account(user.id, rule.wallet_id)
                tx = self._ledger.post_transaction(
                    reference=f"SPL-W-{uuid.uuid4().hex[:10].upper()}",
                    tx_type=LedgerTxType.WALLET_ALLOCATION,
                    idempotency_key=f"split:{execution.id}:rule:{rule.rule_id}",
                    description=f"Split allocation to wallet ({rule.name})",
                    lines=[
                        PostingLine(collection_acct.id, LedgerDirection.DEBIT, planned.requested_amount_kobo),
                        PostingLine(wallet_acct.id, LedgerDirection.CREDIT, planned.requested_amount_kobo),
                    ],
                )
                item = SplitExecutionItem(
                    split_execution_id=execution.id,
                    split_rule_id=rule.rule_id,
                    destination_type=rule.destination_type,
                    wallet_id=rule.wallet_id,
                    priority_snapshot=rule.priority,
                    allocation_method_snapshot=rule.allocation_method.value,
                    requested_amount_kobo=planned.requested_amount_kobo,
                    available_amount_kobo=remaining_kobo,
                    allocated_amount_kobo=planned.requested_amount_kobo,
                    status=SplitItemStatus.SUCCESS,
                    ledger_transaction_id=tx.id,
                )
                self._db.add(item)
                items.append(item)
                remaining_kobo -= planned.requested_amount_kobo
                actual_allocated += planned.requested_amount_kobo
                continue

            # Beneficiary outbound transfer path
            if tier_limit is not None:
                if not tier_limit.allow_disbursement:
                    item = SplitExecutionItem(
                        split_execution_id=execution.id,
                        split_rule_id=rule.rule_id,
                        destination_type=rule.destination_type,
                        beneficiary_id=rule.beneficiary_id,
                        priority_snapshot=rule.priority,
                        allocation_method_snapshot=rule.allocation_method.value,
                        requested_amount_kobo=planned.requested_amount_kobo,
                        available_amount_kobo=remaining_kobo,
                        allocated_amount_kobo=0,
                        status=SplitItemStatus.SKIPPED_LIMIT_EXCEEDED,
                        skip_or_fail_reason="KYC tier does not permit disbursement",
                    )
                    self._db.add(item)
                    items.append(item)
                    continue
                if (
                    planned.requested_amount_kobo > tier_limit.per_transfer_limit_kobo
                    or daily_used + planned.requested_amount_kobo > tier_limit.daily_transfer_limit_kobo
                ):
                    item = SplitExecutionItem(
                        split_execution_id=execution.id,
                        split_rule_id=rule.rule_id,
                        destination_type=rule.destination_type,
                        beneficiary_id=rule.beneficiary_id,
                        priority_snapshot=rule.priority,
                        allocation_method_snapshot=rule.allocation_method.value,
                        requested_amount_kobo=planned.requested_amount_kobo,
                        available_amount_kobo=remaining_kobo,
                        allocated_amount_kobo=0,
                        status=SplitItemStatus.SKIPPED_LIMIT_EXCEEDED,
                        skip_or_fail_reason="Exceeds KYC tier transfer limit",
                    )
                    self._db.add(item)
                    items.append(item)
                    continue

            beneficiary = self._db.get(Beneficiary, rule.beneficiary_id)
            if beneficiary is None or beneficiary.deleted_at is not None:
                item = SplitExecutionItem(
                    split_execution_id=execution.id,
                    split_rule_id=rule.rule_id,
                    destination_type=rule.destination_type,
                    beneficiary_id=rule.beneficiary_id,
                    priority_snapshot=rule.priority,
                    allocation_method_snapshot=rule.allocation_method.value,
                    requested_amount_kobo=planned.requested_amount_kobo,
                    available_amount_kobo=remaining_kobo,
                    allocated_amount_kobo=0,
                    status=SplitItemStatus.FAILED,
                    skip_or_fail_reason="Beneficiary not found or deleted",
                )
                self._db.add(item)
                items.append(item)
                continue

            idem_key = f"split_{execution.id.hex[:12]}_{rule.rule_id.hex[:12]}"
            reserve_tx = self._ledger.post_transaction(
                reference=f"RSV-{uuid.uuid4().hex[:10].upper()}",
                tx_type=LedgerTxType.PAYOUT_RESERVE,
                idempotency_key=f"reserve:{idem_key}",
                description=f"Reserve payout to {beneficiary.name}",
                lines=[
                    PostingLine(collection_acct.id, LedgerDirection.DEBIT, planned.requested_amount_kobo),
                    PostingLine(payout_clearing.id, LedgerDirection.CREDIT, planned.requested_amount_kobo),
                ],
            )
            item = SplitExecutionItem(
                split_execution_id=execution.id,
                split_rule_id=rule.rule_id,
                destination_type=rule.destination_type,
                beneficiary_id=rule.beneficiary_id,
                priority_snapshot=rule.priority,
                allocation_method_snapshot=rule.allocation_method.value,
                requested_amount_kobo=planned.requested_amount_kobo,
                available_amount_kobo=remaining_kobo,
                allocated_amount_kobo=planned.requested_amount_kobo,
                status=SplitItemStatus.PENDING,
                ledger_transaction_id=reserve_tx.id,
            )
            self._db.add(item)
            self._db.flush()

            transfer = Transfer(
                user_id=user.id,
                split_execution_item_id=item.id,
                beneficiary_id=beneficiary.id,
                provider=self._payment.provider_name,
                idempotency_key=idem_key,
                amount_kobo=planned.requested_amount_kobo,
                currency="NGN",
                status=OutboundTransferStatus.PENDING,
                reserve_ledger_tx_id=reserve_tx.id,
            )
            self._db.add(transfer)
            self._db.flush()

            items.append(item)
            pending_dispatches.append((item, transfer, beneficiary, rule.name))
            remaining_kobo -= planned.requested_amount_kobo
            actual_allocated += planned.requested_amount_kobo
            daily_used += planned.requested_amount_kobo

        execution.total_allocated_kobo = actual_allocated
        execution.remainder_kobo = remaining_kobo
        self._db.commit()

        # Dispatch external transfers after committing ledger reserves
        for item, transfer, beneficiary, rule_name in pending_dispatches:
            try:
                res = await self._payment.initiate_transfer(
                    amount_kobo=transfer.amount_kobo,
                    recipient=TransferRecipient(
                        name=beneficiary.account_name,
                        bank_code=beneficiary.bank_code,
                        account_number=beneficiary.account_number,
                    ),
                    idempotency_key=transfer.idempotency_key,
                    narration=beneficiary.narration or f"PaySplit: {rule_name}",
                )
                transfer.provider_reference = res.provider_reference
                if res.status == TransferStatus.SUCCESS:
                    transfer.status = OutboundTransferStatus.SUCCESS
                    settle_tx = self._ledger.post_transaction(
                        reference=f"STL-{uuid.uuid4().hex[:10].upper()}",
                        tx_type=LedgerTxType.PAYOUT_SETTLE,
                        idempotency_key=f"settle:{transfer.idempotency_key}",
                        lines=[
                            PostingLine(payout_clearing.id, LedgerDirection.DEBIT, transfer.amount_kobo),
                            PostingLine(external_settled.id, LedgerDirection.CREDIT, transfer.amount_kobo),
                        ],
                    )
                    transfer.settlement_ledger_tx_id = settle_tx.id
                    item.status = SplitItemStatus.SUCCESS
                elif res.status == TransferStatus.FAILED:
                    transfer.status = OutboundTransferStatus.FAILED
                    transfer.failure_reason = res.failure_reason
                    rev_tx = self._ledger.post_transaction(
                        reference=f"REV-{uuid.uuid4().hex[:10].upper()}",
                        tx_type=LedgerTxType.PAYOUT_REVERSAL,
                        idempotency_key=f"reverse:{transfer.idempotency_key}",
                        lines=[
                            PostingLine(payout_clearing.id, LedgerDirection.DEBIT, transfer.amount_kobo),
                            PostingLine(collection_acct.id, LedgerDirection.CREDIT, transfer.amount_kobo),
                        ],
                    )
                    transfer.reversal_ledger_tx_id = rev_tx.id
                    item.status = SplitItemStatus.FAILED
                    item.allocated_amount_kobo = 0
                    item.skip_or_fail_reason = res.failure_reason or "Provider rejected transfer"
                    execution.total_allocated_kobo -= transfer.amount_kobo
                    execution.remainder_kobo += transfer.amount_kobo
            except PaymentProviderError as exc:
                # Uncertain/timeout: keep PENDING so Task 8 reconciliation can verify before retry
                transfer.failure_reason = str(exc)

        execution.status = self._compute_overall_status(items)
        if execution.status != SplitExecutionStatus.PENDING:
            execution.completed_at = datetime.now(timezone.utc)

        self._audit.log(
            action="split.executed",
            resource_type="split_execution",
            actor_user_id=user.id,
            resource_id=execution.id,
            ip_address=ip_address,
            details={
                "trigger_type": trigger_type.value,
                "source_amount_kobo": source_amount_kobo,
                "total_allocated_kobo": execution.total_allocated_kobo,
                "status": execution.status.value,
            },
        )
        self._db.commit()
        self._db.refresh(execution)

        status_label = execution.status.value.replace("_", " ")
        skipped = [i for i in items if i.status.value == "skipped"]
        NotificationService(self._db).notify(
            user.id,
            type="split.executed",
            title=f"Salary split {status_label}",
            body=(
                f"{execution.total_allocated_kobo} kobo allocated, {execution.remainder_kobo} kobo left in your "
                f"collection account." + (f" {len(skipped)} rule(s) skipped for insufficient funds." if skipped else "")
            ),
        )

        try:
            await self._email.send_email(
                to=user.email,
                subject=f"PaySplit Execution {execution.status.value.replace('_', ' ').title()}",
                html_body=(
                    f"<p>Hello {user.first_name}, your {trigger_type.value} split processed "
                    f"<b>{execution.total_allocated_kobo}</b> kobo with "
                    f"<b>{execution.remainder_kobo}</b> kobo remaining in your collection account.</p>"
                ),
                idempotency_key=f"split-summary-{execution.id}",
            )
        except EmailProviderError as exc:
            logger.warning("Split summary email failed", extra={"extra_data": {"reason": str(exc)}})

        return _to_response(execution, items)

    @staticmethod
    def _compute_overall_status(items: list[SplitExecutionItem]) -> SplitExecutionStatus:
        if not items:
            return SplitExecutionStatus.SUCCESSFUL
        statuses = {i.status for i in items}
        if SplitItemStatus.PENDING in statuses:
            return SplitExecutionStatus.PENDING
        if statuses == {SplitItemStatus.SUCCESS}:
            return SplitExecutionStatus.SUCCESSFUL
        if SplitItemStatus.SUCCESS in statuses:
            return SplitExecutionStatus.PARTIALLY_COMPLETED
        return SplitExecutionStatus.FAILED

    async def execute_for_credit(self, credit_id: uuid.UUID) -> SplitExecutionResponse:
        credit = self._db.scalar(
            select(IncomingCredit).where(IncomingCredit.id == credit_id).with_for_update()
        )
        if credit is None or credit.status != IncomingCreditStatus.CONFIRMED:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Confirmed incoming credit not found.")

        existing = self._db.scalar(
            select(SplitExecution).where(SplitExecution.incoming_credit_id == credit.id)
        )
        if existing is not None:
            items = self._db.scalars(
                select(SplitExecutionItem).where(SplitExecutionItem.split_execution_id == existing.id)
            ).all()
            return _to_response(existing, list(items))

        user = self._db.get(User, credit.user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        collection_acct = self._ledger.get_or_create_collection_account(user.id)
        self._ledger.lock_account(collection_acct.id)
        available = min(credit.amount_kobo, self._ledger.get_balance_kobo(collection_acct.id))

        return await self._run_plan(
            user=user,
            collection_acct=collection_acct,
            trigger_type=SplitTriggerType.AUTOMATIC,
            source_amount_kobo=credit.amount_kobo,
            available_kobo=available,
            incoming_credit_id=credit.id,
        )

    async def execute_manual(self, user: User, ip_address: str | None = None) -> SplitExecutionResponse:
        collection_acct = self._ledger.get_or_create_collection_account(user.id)
        self._ledger.lock_account(collection_acct.id)
        available = self._ledger.get_balance_kobo(collection_acct.id)
        if available <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No eligible unallocated funds available in your salary collection account.",
            )
        return await self._run_plan(
            user=user,
            collection_acct=collection_acct,
            trigger_type=SplitTriggerType.MANUAL,
            source_amount_kobo=available,
            available_kobo=available,
            incoming_credit_id=None,
            ip_address=ip_address,
        )
