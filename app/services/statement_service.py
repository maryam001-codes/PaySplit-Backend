import calendar
import csv
from datetime import date, datetime, timezone
import io
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.destination import Wallet
from app.models.enums import IncomingCreditStatus, LedgerAccountType, LedgerDirection, LedgerTxType
from app.models.kyc import VirtualAccount
from app.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction
from app.models.split import IncomingCredit, SplitExecution, SplitExecutionItem
from app.models.transfer import Transfer
from app.models.user import User
from app.schemas.reporting import (
    DashboardResponse,
    DashboardSalaryAccount,
    DashboardSplitSummary,
    DashboardWalletItem,
    PaginatedTransactionsResponse,
    TransactionItemResponse,
    TransactionReceiptResponse,
)
from app.schemas.split import SplitExecutionItemResponse, SplitExecutionResponse
from app.services.ledger_service import LedgerService


def next_expected_date(expected_day: int | None, today: date | None = None) -> date | None:
    """Compute the next expected monthly salary date, clamping day to month-end."""
    if expected_day is None:
        return None
    ref = today or datetime.now(timezone.utc).date()
    last_day_this_month = calendar.monthrange(ref.year, ref.month)[1]
    candidate = date(ref.year, ref.month, min(expected_day, last_day_this_month))
    if candidate >= ref:
        return candidate
    next_month = 1 if ref.month == 12 else ref.month + 1
    next_year = ref.year + 1 if ref.month == 12 else ref.year
    last_day_next = calendar.monthrange(next_year, next_month)[1]
    return date(next_year, next_month, min(expected_day, last_day_next))


class StatementService:
    """Read-only reporting for dashboard, split history, transactions, receipts, and CSV statements."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._ledger = LedgerService(db)

    def _user_ledger_account_ids(self, user_id: uuid.UUID) -> list[uuid.UUID]:
        return list(
            self._db.scalars(select(LedgerAccount.id).where(LedgerAccount.user_id == user_id)).all()
        )

    def _tx_amount_and_status(self, tx: LedgerTransaction) -> tuple[int, str]:
        # Each LedgerTransaction is balanced; sum of CREDIT entries equals transaction magnitude.
        amt = int(
            self._db.scalar(
                select(func.coalesce(func.sum(LedgerEntry.amount_kobo), 0)).where(
                    LedgerEntry.ledger_transaction_id == tx.id,
                    LedgerEntry.direction == LedgerDirection.CREDIT,
                )
            )
            or 0
        )
        if tx.tx_type == LedgerTxType.PAYOUT_RESERVE:
            tr = self._db.scalar(select(Transfer).where(Transfer.reserve_ledger_tx_id == tx.id))
            return amt, tr.status.value if tr else "pending"
        return amt, "completed"

    def _query_user_transactions(
        self,
        user: User,
        *,
        tx_type: LedgerTxType | None = None,
        search: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[LedgerTransaction]:
        acct_ids = self._user_ledger_account_ids(user.id)
        if not acct_ids:
            return []
        tx_ids_subq = (
            select(LedgerEntry.ledger_transaction_id)
            .where(LedgerEntry.ledger_account_id.in_(acct_ids))
            .distinct()
        )
        stmt = select(LedgerTransaction).where(LedgerTransaction.id.in_(tx_ids_subq))
        if tx_type is not None:
            stmt = stmt.where(LedgerTransaction.tx_type == tx_type)
        if search:
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                LedgerTransaction.reference.ilike(term) | LedgerTransaction.description.ilike(term)
            )
        if date_from is not None:
            stmt = stmt.where(LedgerTransaction.created_at >= date_from)
        if date_to is not None:
            stmt = stmt.where(LedgerTransaction.created_at <= date_to)
        return list(self._db.scalars(stmt.order_by(LedgerTransaction.created_at.desc())).all())

    def get_dashboard(self, user: User) -> DashboardResponse:
        va = self._db.scalar(select(VirtualAccount).where(VirtualAccount.user_id == user.id))
        salary_account = (
            DashboardSalaryAccount(
                account_number=va.account_number,
                account_name=va.account_name,
                bank_name=va.bank_name,
                status=va.status,
            )
            if va
            else None
        )

        col_acct = self._db.scalar(
            select(LedgerAccount).where(
                LedgerAccount.user_id == user.id,
                LedgerAccount.account_type == LedgerAccountType.USER_SALARY_COLLECTION,
            )
        )
        col_balance = self._ledger.get_balance_kobo(col_acct.id) if col_acct else 0

        wallets = self._db.scalars(
            select(Wallet).where(Wallet.user_id == user.id, Wallet.deleted_at.is_(None))
        ).all()
        wallet_items: list[DashboardWalletItem] = []
        total_wallet_balance = 0
        for w in wallets:
            w_acct = self._db.scalar(select(LedgerAccount).where(LedgerAccount.wallet_id == w.id))
            bal = self._ledger.get_balance_kobo(w_acct.id) if w_acct else 0
            total_wallet_balance += bal
            progress = (
                round(min(100.0, (bal / w.target_amount_kobo) * 100.0), 2)
                if w.target_amount_kobo and w.target_amount_kobo > 0
                else None
            )
            wallet_items.append(
                DashboardWalletItem(
                    id=w.id,
                    name=w.name,
                    category=w.category,
                    balance_kobo=bal,
                    target_amount_kobo=w.target_amount_kobo,
                    target_progress_percent=progress,
                )
            )

        total_salary = int(
            self._db.scalar(
                select(func.coalesce(func.sum(IncomingCredit.amount_kobo), 0)).where(
                    IncomingCredit.user_id == user.id,
                    IncomingCredit.status == IncomingCreditStatus.CONFIRMED,
                )
            )
            or 0
        )
        total_allocated = int(
            self._db.scalar(
                select(func.coalesce(func.sum(SplitExecution.total_allocated_kobo), 0)).where(
                    SplitExecution.user_id == user.id
                )
            )
            or 0
        )

        recent_splits_rows = self._db.scalars(
            select(SplitExecution)
            .where(SplitExecution.user_id == user.id)
            .order_by(SplitExecution.created_at.desc())
            .limit(5)
        ).all()
        recent_splits = [
            DashboardSplitSummary(
                id=s.id,
                trigger_type=s.trigger_type,
                source_amount_kobo=s.source_amount_kobo,
                total_allocated_kobo=s.total_allocated_kobo,
                remainder_kobo=s.remainder_kobo,
                status=s.status,
                created_at=s.created_at,
            )
            for s in recent_splits_rows
        ]

        recent_txs = self._query_user_transactions(user)[:10]
        recent_tx_items = []
        for tx in recent_txs:
            amt, st = self._tx_amount_and_status(tx)
            recent_tx_items.append(
                TransactionItemResponse(
                    id=tx.id,
                    reference=tx.reference,
                    tx_type=tx.tx_type,
                    amount_kobo=amt,
                    currency="NGN",
                    status=st,
                    description=tx.description,
                    created_at=tx.created_at,
                )
            )

        return DashboardResponse(
            kyc_tier=user.kyc_tier,
            email_verified=user.email_verified_at is not None,
            salary_account=salary_account,
            collection_balance_kobo=col_balance,
            total_wallet_balance_kobo=total_wallet_balance,
            total_salary_received_kobo=total_salary,
            total_allocated_kobo=total_allocated,
            next_expected_salary_date=next_expected_date(user.expected_salary_day),
            wallets=wallet_items,
            recent_splits=recent_splits,
            recent_transactions=recent_tx_items,
        )

    def list_splits(self, user: User, *, limit: int = 20, offset: int = 0) -> list[SplitExecutionResponse]:
        rows = self._db.scalars(
            select(SplitExecution)
            .where(SplitExecution.user_id == user.id)
            .order_by(SplitExecution.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        results: list[SplitExecutionResponse] = []
        for s in rows:
            items = self._db.scalars(
                select(SplitExecutionItem).where(SplitExecutionItem.split_execution_id == s.id)
            ).all()
            results.append(
                SplitExecutionResponse(
                    id=s.id,
                    incoming_credit_id=s.incoming_credit_id,
                    trigger_type=s.trigger_type,
                    source_amount_kobo=s.source_amount_kobo,
                    total_allocated_kobo=s.total_allocated_kobo,
                    remainder_kobo=s.remainder_kobo,
                    status=s.status,
                    created_at=s.created_at,
                    completed_at=s.completed_at,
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
            )
        return results

    def get_split_detail(self, user: User, split_id: uuid.UUID) -> SplitExecutionResponse:
        s = self._db.scalar(
            select(SplitExecution).where(SplitExecution.id == split_id, SplitExecution.user_id == user.id)
        )
        if s is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Split execution not found.")
        items = self._db.scalars(
            select(SplitExecutionItem).where(SplitExecutionItem.split_execution_id == s.id)
        ).all()
        return SplitExecutionResponse(
            id=s.id,
            incoming_credit_id=s.incoming_credit_id,
            trigger_type=s.trigger_type,
            source_amount_kobo=s.source_amount_kobo,
            total_allocated_kobo=s.total_allocated_kobo,
            remainder_kobo=s.remainder_kobo,
            status=s.status,
            created_at=s.created_at,
            completed_at=s.completed_at,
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

    def list_transactions(
        self,
        user: User,
        *,
        tx_type: LedgerTxType | None = None,
        search: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedTransactionsResponse:
        all_rows = self._query_user_transactions(
            user, tx_type=tx_type, search=search, date_from=date_from, date_to=date_to
        )
        sliced = all_rows[offset : offset + limit]
        items: list[TransactionItemResponse] = []
        for tx in sliced:
            amt, st = self._tx_amount_and_status(tx)
            items.append(
                TransactionItemResponse(
                    id=tx.id,
                    reference=tx.reference,
                    tx_type=tx.tx_type,
                    amount_kobo=amt,
                    currency="NGN",
                    status=st,
                    description=tx.description,
                    created_at=tx.created_at,
                )
            )
        return PaginatedTransactionsResponse(total=len(all_rows), limit=limit, offset=offset, items=items)

    def get_receipt(self, user: User, tx_id: uuid.UUID) -> TransactionReceiptResponse:
        acct_ids = set(self._user_ledger_account_ids(user.id))
        tx = self._db.get(LedgerTransaction, tx_id)
        if tx is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")

        entries = self._db.scalars(
            select(LedgerEntry).where(LedgerEntry.ledger_transaction_id == tx.id)
        ).all()
        if not any(e.ledger_account_id in acct_ids for e in entries):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")

        amt, st = self._tx_amount_and_status(tx)
        debit_entry = next((e for e in entries if e.direction == LedgerDirection.DEBIT), None)
        credit_entry = next((e for e in entries if e.direction == LedgerDirection.CREDIT), None)
        source_acct = self._db.get(LedgerAccount, debit_entry.ledger_account_id) if debit_entry else None
        dest_acct = self._db.get(LedgerAccount, credit_entry.ledger_account_id) if credit_entry else None

        provider_ref: str | None = None
        if tx.tx_type == LedgerTxType.SALARY_PAYIN:
            ic = self._db.scalar(select(IncomingCredit).where(IncomingCredit.ledger_transaction_id == tx.id))
            provider_ref = ic.provider_tx_ref if ic else None
        elif tx.tx_type in {LedgerTxType.PAYOUT_RESERVE, LedgerTxType.PAYOUT_SETTLE, LedgerTxType.PAYOUT_REVERSAL}:
            tr = self._db.scalar(
                select(Transfer).where(
                    (Transfer.reserve_ledger_tx_id == tx.id)
                    | (Transfer.settlement_ledger_tx_id == tx.id)
                    | (Transfer.reversal_ledger_tx_id == tx.id)
                )
            )
            provider_ref = tr.provider_reference if tr else None

        return TransactionReceiptResponse(
            transaction_id=tx.id,
            reference=tx.reference,
            tx_type=tx.tx_type,
            amount_kobo=amt,
            currency="NGN",
            status=st,
            description=tx.description,
            source=source_acct.account_type.value if source_acct else "unknown",
            destination=dest_acct.account_type.value if dest_acct else "unknown",
            provider_reference=provider_ref,
            created_at=tx.created_at,
        )

    def export_statement_csv(
        self,
        user: User,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> str:
        rows = self._query_user_transactions(user, date_from=date_from, date_to=date_to)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["reference", "tx_type", "amount_kobo", "currency", "status", "description", "created_at"])
        for tx in rows:
            amt, st = self._tx_amount_and_status(tx)
            writer.writerow(
                [
                    tx.reference,
                    tx.tx_type.value,
                    amt,
                    "NGN",
                    st,
                    tx.description or "",
                    tx.created_at.isoformat(),
                ]
            )
        return buf.getvalue()
