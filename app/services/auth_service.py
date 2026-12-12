from datetime import datetime, timedelta, timezone
import logging

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import create_access_token, generate_token, hash_password, hash_token, verify_password
from app.models.enums import AuthTokenType
from app.models.user import AuthToken, User
from app.ports.email import EmailProvider, EmailProviderError
from app.schemas.auth import RegisterRequest, TokenPairResponse, UserSummary
from app.services.audit_service import AuditService

from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _to_user_summary(user: User) -> UserSummary:
    return UserSummary(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        email_verified=user.email_verified_at is not None,
        kyc_tier=user.kyc_tier,
        created_at=user.created_at,
    )


class AuthService:
    """Handles user registration, email verification, sessions, and password resets."""

    def __init__(self, db: Session, settings: Settings, email_provider: EmailProvider) -> None:
        self._db = db
        self._settings = settings
        self._email = email_provider
        self._audit = AuditService(db)

    async def _send_safe(self, *, to: str, subject: str, html_body: str, idempotency_key: str) -> None:
        try:
            await self._email.send_email(
                to=to,
                subject=subject,
                html_body=html_body,
                idempotency_key=idempotency_key,
            )
        except EmailProviderError as exc:
            logger.warning("Email dispatch failed", extra={"extra_data": {"reason": str(exc)}})

    def _issue_opaque_token(self, user: User, token_type: AuthTokenType, ttl: timedelta) -> str:
        raw = generate_token()
        self._db.add(
            AuthToken(
                user_id=user.id,
                token_type=token_type,
                token_hash=hash_token(raw),
                expires_at=_utc_now() + ttl,
            )
        )
        self._db.flush()
        return raw

    async def register(self, payload: RegisterRequest, ip_address: str | None = None) -> UserSummary:
        existing = self._db.scalar(select(User).where(User.email == payload.email))
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        user = User(
            first_name=payload.first_name.strip(),
            last_name=payload.last_name.strip(),
            email=payload.email,
            password_hash=hash_password(payload.password),
        )
        self._db.add(user)
        self._db.flush()

        raw_token = self._issue_opaque_token(user, AuthTokenType.EMAIL_VERIFY, timedelta(hours=24))
        self._audit.log(
            action="auth.register",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        self._db.commit()

        await self._send_safe(
            to=user.email,
            subject="Verify your PaySplit email",
            html_body=f"<p>Welcome to PaySplit, {user.first_name}. Use this verification token: <code>{raw_token}</code></p>",
            idempotency_key=f"verify-{user.id}-{hash_token(raw_token)[:12]}",
        )
        return _to_user_summary(user)

    def verify_email(self, raw_token: str, ip_address: str | None = None) -> None:
        token_row = self._db.scalar(
            select(AuthToken).where(
                AuthToken.token_hash == hash_token(raw_token),
                AuthToken.token_type == AuthTokenType.EMAIL_VERIFY,
            )
        )
        now = _utc_now()
        if token_row is None or token_row.used_at is not None or _as_utc(token_row.expires_at) < now:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired verification token.")

        user = self._db.get(User, token_row.user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        token_row.used_at = now
        if user.email_verified_at is None:
            user.email_verified_at = now

        self._audit.log(
            action="auth.verify_email",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        self._db.commit()

    async def resend_verification(self, email: str, ip_address: str | None = None) -> None:
        user = self._db.scalar(select(User).where(User.email == email))
        if user is None or user.email_verified_at is not None:
            return
        raw_token = self._issue_opaque_token(user, AuthTokenType.EMAIL_VERIFY, timedelta(hours=24))
        self._audit.log(
            action="auth.resend_verification",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        self._db.commit()

        await self._send_safe(
            to=user.email,
            subject="Verify your PaySplit email",
            html_body=f"<p>Your PaySplit verification token: <code>{raw_token}</code></p>",
            idempotency_key=f"verify-resend-{user.id}-{hash_token(raw_token)[:12]}",
        )

    def login(self, email: str, password: str, ip_address: str | None = None) -> TokenPairResponse:
        user = self._db.scalar(select(User).where(User.email == email))
        if user is None or not verify_password(password, user.password_hash):
            self._audit.log(
                action="auth.login_failed",
                resource_type="user",
                actor_user_id=user.id if user else None,
                ip_address=ip_address,
            )
            self._db.commit()
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive.")

        access = create_access_token(user_id=user.id, settings=self._settings)
        refresh = self._issue_opaque_token(
            user, AuthTokenType.REFRESH, timedelta(days=self._settings.refresh_token_expire_days)
        )
        self._audit.log(
            action="auth.login",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        self._db.commit()
        NotificationService(self._db).notify(
            user.id,
            type="security.login",
            title="New sign-in to your account",
            body="If this was not you, reset your password now.",
        )
        return TokenPairResponse(access_token=access, refresh_token=refresh, user=_to_user_summary(user))

    def refresh_session(self, raw_refresh_token: str, ip_address: str | None = None) -> TokenPairResponse:
        token_row = self._db.scalar(
            select(AuthToken).where(
                AuthToken.token_hash == hash_token(raw_refresh_token),
                AuthToken.token_type == AuthTokenType.REFRESH,
            )
        )
        now = _utc_now()
        if token_row is None or token_row.used_at is not None or _as_utc(token_row.expires_at) < now:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token.")

        user = self._db.get(User, token_row.user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is inactive or not found.")

        token_row.used_at = now
        access = create_access_token(user_id=user.id, settings=self._settings)
        new_refresh = self._issue_opaque_token(
            user, AuthTokenType.REFRESH, timedelta(days=self._settings.refresh_token_expire_days)
        )
        self._audit.log(
            action="auth.refresh",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        self._db.commit()
        return TokenPairResponse(access_token=access, refresh_token=new_refresh, user=_to_user_summary(user))

    async def forgot_password(self, email: str, ip_address: str | None = None) -> None:
        user = self._db.scalar(select(User).where(User.email == email))
        if user is None or not user.is_active:
            return
        raw_token = self._issue_opaque_token(user, AuthTokenType.PASSWORD_RESET, timedelta(hours=1))
        self._audit.log(
            action="auth.forgot_password",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        self._db.commit()

        await self._send_safe(
            to=user.email,
            subject="Reset your PaySplit password",
            html_body=f"<p>Use this password reset token: <code>{raw_token}</code></p>",
            idempotency_key=f"reset-{user.id}-{hash_token(raw_token)[:12]}",
        )

    def reset_password(self, raw_token: str, new_password: str, ip_address: str | None = None) -> None:
        token_row = self._db.scalar(
            select(AuthToken).where(
                AuthToken.token_hash == hash_token(raw_token),
                AuthToken.token_type == AuthTokenType.PASSWORD_RESET,
            )
        )
        now = _utc_now()
        if token_row is None or token_row.used_at is not None or _as_utc(token_row.expires_at) < now:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token.")

        user = self._db.get(User, token_row.user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        user.password_hash = hash_password(new_password)
        token_row.used_at = now
        self._db.execute(
            update(AuthToken)
            .where(
                AuthToken.user_id == user.id,
                AuthToken.token_type == AuthTokenType.REFRESH,
                AuthToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        self._audit.log(
            action="auth.reset_password",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        self._db.commit()
