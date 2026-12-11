import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Enum as SAEnum, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import KycIdType, KycStatus, VirtualAccountStatus
from app.models.user import utc_now


class KycVerification(Base):
    """Normalized regional KYC verification state."""

    __tablename__ = "kyc_verifications"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    country: Mapped[str] = mapped_column(String(2), nullable=False)
    id_type: Mapped[KycIdType] = mapped_column(SAEnum(KycIdType, name="kyc_id_type"), nullable=False)
    id_number_masked: Mapped[str] = mapped_column(String(16), nullable=False)
    id_number_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[KycStatus] = mapped_column(
        SAEnum(KycStatus, name="kyc_status"), nullable=False, default=KycStatus.NOT_STARTED
    )
    liveness_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_summary_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class VirtualAccount(Base):
    """Dedicated salary collection account provisioned per eligible user."""

    __tablename__ = "virtual_accounts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    ledger_account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("ledger_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_account_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    account_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    account_name: Mapped[str] = mapped_column(String(150), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[VirtualAccountStatus] = mapped_column(
        SAEnum(VirtualAccountStatus, name="virtual_account_status"),
        nullable=False,
        default=VirtualAccountStatus.PENDING,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
