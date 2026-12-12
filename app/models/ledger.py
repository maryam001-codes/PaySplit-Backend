import uuid
from datetime import datetime

from sqlalchemy import event
from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import LedgerAccountType, LedgerDirection, LedgerTxType
from app.models.user import utc_now


class LedgerAccount(Base):
    """Double-entry ledger account (user collection, wallet, or system clearing)."""

    __tablename__ = "ledger_accounts"
    __table_args__ = (
        Index(
            "uq_ledger_accounts_user_collection",
            "user_id",
            "account_type",
            unique=True,
            postgresql_where=text("account_type = 'user_salary_collection'"),
            sqlite_where=text("account_type = 'user_salary_collection'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    account_type: Mapped[LedgerAccountType] = mapped_column(
        SAEnum(LedgerAccountType, name="ledger_account_type", values_callable=lambda obj: [e.value for e in obj]),
        nullable=False,
    )
    wallet_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("wallets.id", ondelete="RESTRICT"), unique=True, nullable=True
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class LedgerTransaction(Base):
    """Atomic financial event grouping balanced debit/credit LedgerEntry rows."""

    __tablename__ = "ledger_transactions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reference: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    tx_type: Mapped[LedgerTxType] = mapped_column(SAEnum(LedgerTxType, name="ledger_tx_type"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class LedgerEntry(Base):
    """Immutable append-only double-entry posting line."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount_kobo > 0", name="ck_ledger_entries_amount_positive"),
        Index("ix_ledger_entries_account_created", "ledger_account_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ledger_transaction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("ledger_transactions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    ledger_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("ledger_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    direction: Mapped[LedgerDirection] = mapped_column(
        SAEnum(LedgerDirection, name="ledger_direction"), nullable=False
    )
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class LedgerImmutableError(RuntimeError):
    """Raised when code tries to change or delete a posted ledger row."""


@event.listens_for(LedgerEntry, "before_update")
@event.listens_for(LedgerEntry, "before_delete")
@event.listens_for(LedgerTransaction, "before_update")
@event.listens_for(LedgerTransaction, "before_delete")
def _block_ledger_mutation(mapper, connection, target) -> None:  # noqa: ARG001
    # Corrections must be new reversing entries. Migration 0003 adds the same
    # rule as a PostgreSQL trigger, so raw SQL cannot bypass it either.
    raise LedgerImmutableError(f"{type(target).__name__} rows are immutable; post a reversing entry instead.")
