from dataclasses import dataclass
import uuid

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models.enums import LedgerAccountType, LedgerDirection, LedgerTxType
from app.models.ledger import LedgerAccount, LedgerEntry, LedgerTransaction


class LedgerError(Exception):
    """Raised when a double-entry ledger invariant is violated."""


@dataclass(frozen=True)
class PostingLine:
    """Single debit or credit line for an atomic LedgerTransaction."""

    ledger_account_id: uuid.UUID
    direction: LedgerDirection
    amount_kobo: int
    currency: str = "NGN"


class LedgerService:
    """Double-entry ledger service enforcing balanced, immutable postings."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_or_create_system_account(self, account_type: LedgerAccountType, currency: str = "NGN") -> LedgerAccount:
        """Fetch or create a singleton system clearing ledger account."""
        stmt = select(LedgerAccount).where(
            LedgerAccount.user_id.is_(None),
            LedgerAccount.account_type == account_type,
            LedgerAccount.currency == currency,
        )
        account = self._db.scalar(stmt)
        if account is None:
            account = LedgerAccount(user_id=None, account_type=account_type, currency=currency)
            self._db.add(account)
            self._db.flush()
        return account

    def get_or_create_collection_account(self, user_id: uuid.UUID, currency: str = "NGN") -> LedgerAccount:
        """Fetch or create the user's dedicated salary collection ledger account."""
        stmt = select(LedgerAccount).where(
            LedgerAccount.user_id == user_id,
            LedgerAccount.account_type == LedgerAccountType.USER_SALARY_COLLECTION,
            LedgerAccount.currency == currency,
        )
        account = self._db.scalar(stmt)
        if account is None:
            account = LedgerAccount(
                user_id=user_id,
                account_type=LedgerAccountType.USER_SALARY_COLLECTION,
                currency=currency,
            )
            self._db.add(account)
            self._db.flush()
        return account

    def get_balance_kobo(self, ledger_account_id: uuid.UUID) -> int:
        """Derive account balance in kobo from immutable ledger entries (credits - debits)."""
        signed_amount = case(
            (LedgerEntry.direction == LedgerDirection.CREDIT, LedgerEntry.amount_kobo),
            else_=-LedgerEntry.amount_kobo,
        )
        stmt = select(func.coalesce(func.sum(signed_amount), 0)).where(
            LedgerEntry.ledger_account_id == ledger_account_id
        )
        result = self._db.scalar(stmt)
        return int(result or 0)

    def lock_account(self, ledger_account_id: uuid.UUID) -> LedgerAccount:
        """Acquire a FOR UPDATE row lock on a ledger account inside an active transaction."""
        stmt = select(LedgerAccount).where(LedgerAccount.id == ledger_account_id).with_for_update()
        account = self._db.scalar(stmt)
        if account is None:
            raise LedgerError(f"Ledger account {ledger_account_id} not found.")
        return account

    def post_transaction(
        self,
        *,
        reference: str,
        tx_type: LedgerTxType,
        idempotency_key: str,
        lines: list[PostingLine],
        description: str | None = None,
        metadata: dict | None = None,
    ) -> LedgerTransaction:
        """Post an atomic, balanced double-entry transaction.

        If idempotency_key already exists, returns the existing LedgerTransaction without duplicating entries.
        """
        existing = self._db.scalar(
            select(LedgerTransaction).where(LedgerTransaction.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return existing

        if len(lines) < 2:
            raise LedgerError("A double-entry transaction requires at least two posting lines.")

        total_debits = 0
        total_credits = 0
        currencies: set[str] = set()
        for line in lines:
            if line.amount_kobo <= 0:
                raise LedgerError("Posting amount_kobo must be strictly positive.")
            currencies.add(line.currency)
            if line.direction == LedgerDirection.DEBIT:
                total_debits += line.amount_kobo
            else:
                total_credits += line.amount_kobo

        if len(currencies) != 1:
            raise LedgerError("All posting lines in a transaction must share the same currency.")
        if total_debits != total_credits or total_debits == 0:
            raise LedgerError(
                f"Unbalanced transaction: debits ({total_debits}) != credits ({total_credits})."
            )

        tx = LedgerTransaction(
            reference=reference,
            tx_type=tx_type,
            idempotency_key=idempotency_key,
            description=description,
            metadata_json=metadata,
        )
        self._db.add(tx)
        self._db.flush()

        for line in lines:
            self._db.add(
                LedgerEntry(
                    ledger_transaction_id=tx.id,
                    ledger_account_id=line.ledger_account_id,
                    direction=line.direction,
                    amount_kobo=line.amount_kobo,
                    currency=line.currency,
                )
            )
        self._db.flush()
        return tx
