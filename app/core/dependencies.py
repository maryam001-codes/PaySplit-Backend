from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.adapters.email.factory import get_email_provider
from app.adapters.payments.factory import get_payment_provider
from app.core.config import Settings, get_settings
from app.core.security import SecurityError, decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.ports.email import EmailProvider
from app.ports.payment import PaymentProvider

bearer_scheme = HTTPBearer(auto_error=False)


def get_email_client(settings: Settings = Depends(get_settings)) -> EmailProvider:
    """Dependency returning the configured EmailProvider."""
    return get_email_provider(settings)


def get_payment_client(settings: Settings = Depends(get_settings)) -> PaymentProvider:
    """Dependency returning the configured PaymentProvider."""
    return get_payment_provider(settings)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Authenticate Bearer JWT and return the active User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    try:
        user_id = decode_access_token(credentials.credentials, settings)
    except SecurityError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive.")
    return user


def get_verified_user(user: User = Depends(get_current_user)) -> User:
    """Require that the authenticated user has verified their email."""
    if user.email_verified_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification is required before proceeding.",
        )
    return user


def get_kyc_approved_user(user: User = Depends(get_verified_user)) -> User:
    """Require that the user has passed KYC approval (kyc_tier >= 1)."""
    if user.kyc_tier < 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="KYC approval is required before performing this financial action.",
        )
    return user
