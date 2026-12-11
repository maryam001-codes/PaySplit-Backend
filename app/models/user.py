import uuid
from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, SmallInteger, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.enums import AuthTokenType


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    """Registered PaySplit user account."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "expected_salary_day IS NULL OR (expected_salary_day >= 1 AND expected_salary_day <= 31)",
            name="ck_users_expected_salary_day_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expected_salary_day: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    kyc_tier: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class AuthToken(Base):
    """Hashed single-use or refresh authentication tokens."""

    __tablename__ = "auth_tokens"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_type: Mapped[AuthTokenType] = mapped_column(SAEnum(AuthTokenType, name="auth_token_type"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class KycTierLimit(Base):
    """Configurable per-transfer and daily disbursement caps by KYC tier."""

    __tablename__ = "kyc_tier_limits"

    tier: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    per_transfer_limit_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    daily_transfer_limit_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    allow_virtual_account: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_disbursement: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
