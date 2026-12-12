import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import (
    AllocationMethod,
    DestinationType,
    IncomingCreditStatus,
    SplitExecutionStatus,
    SplitItemStatus,
    SplitRuleStatus,
    SplitTriggerType,
)
from app.models.user import utc_now


class SplitRule(Base):
    """User-defined salary allocation instruction (one rule per destination)."""

    __tablename__ = "split_rules"
    __table_args__ = (
        CheckConstraint("priority >= 1 AND priority <= 10", name="ck_split_rules_priority_range"),
        CheckConstraint(
            "(destination_type = 'wallet' AND wallet_id IS NOT NULL AND beneficiary_id IS NULL) OR "
            "(destination_type = 'beneficiary' AND beneficiary_id IS NOT NULL AND wallet_id IS NULL)",
            name="ck_split_rules_destination_xor",
        ),
        CheckConstraint(
            "(allocation_method = 'fixed' AND amount_kobo > 0 AND percentage_bps IS NULL) OR "
            "(allocation_method = 'percentage' AND percentage_bps > 0 AND percentage_bps <= 10000 AND amount_kobo IS NULL)",
            name="ck_split_rules_allocation_valid",
        ),
        Index(
            "uq_split_rules_active_wallet",
            "wallet_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND wallet_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND wallet_id IS NOT NULL"),
        ),
        Index(
            "uq_split_rules_active_beneficiary",
            "beneficiary_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND beneficiary_id IS NOT NULL"),
            sqlite_where=text("deleted_at IS NULL AND beneficiary_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    destination_type: Mapped[DestinationType] = mapped_column(
        SAEnum(DestinationType, name="destination_type", values_callable=lambda obj: [e.value for e in obj]),
        nullable=False,
    )
    wallet_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=True)
    beneficiary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("beneficiaries.id", ondelete="RESTRICT"), nullable=True
    )
    allocation_method: Mapped[AllocationMethod] = mapped_column(
        SAEnum(AllocationMethod, name="allocation_method", values_callable=lambda obj: [e.value for e in obj]),
        nullable=False,
    )
    amount_kobo: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    percentage_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[SplitRuleStatus] = mapped_column(
        SAEnum(SplitRuleStatus, name="split_rule_status"), nullable=False, default=SplitRuleStatus.DRAFT
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class IncomingCredit(Base):
    """Idempotent record of an incoming pay-in to a user's virtual account."""

    __tablename__ = "incoming_credits"
    __table_args__ = (
        CheckConstraint("amount_kobo > 0", name="ck_incoming_credits_amount_positive"),
        UniqueConstraint("provider", "provider_tx_ref", name="uq_incoming_credits_provider_ref"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    virtual_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("virtual_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_tx_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    status: Mapped[IncomingCreditStatus] = mapped_column(
        SAEnum(IncomingCreditStatus, name="incoming_credit_status"), nullable=False, default=IncomingCreditStatus.PENDING
    )
    ledger_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("ledger_transactions.id", ondelete="RESTRICT"), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class SplitExecution(Base):
    """Execution record for an automatic pay-in split or manual Run Now."""

    __tablename__ = "split_executions"
    __table_args__ = (
        Index(
            "uq_split_executions_credit",
            "incoming_credit_id",
            unique=True,
            postgresql_where=text("incoming_credit_id IS NOT NULL"),
            sqlite_where=text("incoming_credit_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    incoming_credit_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("incoming_credits.id", ondelete="RESTRICT"), nullable=True
    )
    trigger_type: Mapped[SplitTriggerType] = mapped_column(
        SAEnum(SplitTriggerType, name="split_trigger_type"), nullable=False
    )
    source_amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_allocated_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    remainder_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[SplitExecutionStatus] = mapped_column(
        SAEnum(SplitExecutionStatus, name="split_execution_status"), nullable=False, default=SplitExecutionStatus.PENDING
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SplitExecutionItem(Base):
    """Per-rule outcome snapshot inside a SplitExecution."""

    __tablename__ = "split_execution_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    split_execution_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("split_executions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    split_rule_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("split_rules.id", ondelete="RESTRICT"), nullable=False
    )
    destination_type: Mapped[DestinationType] = mapped_column(
        # Must match split_rules.destination_type: both columns share one PostgreSQL enum type.
        SAEnum(DestinationType, name="destination_type", values_callable=lambda obj: [e.value for e in obj]),
        nullable=False
    )
    wallet_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=True)
    beneficiary_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("beneficiaries.id", ondelete="RESTRICT"), nullable=True
    )
    priority_snapshot: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    allocation_method_snapshot: Mapped[str] = mapped_column(String(16), nullable=False)
    requested_amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    available_amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    allocated_amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[SplitItemStatus] = mapped_column(
        SAEnum(SplitItemStatus, name="split_item_status"), nullable=False, default=SplitItemStatus.PENDING
    )
    skip_or_fail_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ledger_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("ledger_transactions.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
