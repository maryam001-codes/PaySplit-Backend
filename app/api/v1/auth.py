from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import get_current_user, get_email_client
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.models.user import User
from app.ports.email import EmailProvider
from app.schemas.auth import (
    EmailActionRequest,
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
    TokenPairResponse,
    UserSummary,
    VerifyEmailRequest,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _auth_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    email_provider: EmailProvider = Depends(get_email_client),
) -> AuthService:
    return AuthService(db, settings, email_provider)


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit(10, 60))],
)
async def register(
    payload: RegisterRequest,
    request: Request,
    svc: AuthService = Depends(_auth_service),
) -> RegisterResponse:
    user = await svc.register(payload, ip_address=_client_ip(request))
    return RegisterResponse(message="Account created. Please verify your email.", user=user)


@router.post("/verify-email", response_model=MessageResponse)
def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    svc: AuthService = Depends(_auth_service),
) -> MessageResponse:
    svc.verify_email(payload.token, ip_address=_client_ip(request))
    return MessageResponse(message="Email verified successfully.")


@router.post(
    "/resend-verification",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit(5, 60))],
)
async def resend_verification(
    payload: EmailActionRequest,
    request: Request,
    svc: AuthService = Depends(_auth_service),
) -> MessageResponse:
    await svc.resend_verification(payload.email, ip_address=_client_ip(request))
    return MessageResponse(message="If an unverified account exists, a verification email has been sent.")


@router.post(
    "/login",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit(10, 60))],
)
def login(
    payload: LoginRequest,
    request: Request,
    svc: AuthService = Depends(_auth_service),
) -> TokenPairResponse:
    return svc.login(payload.email, payload.password, ip_address=_client_ip(request))


@router.post("/refresh", response_model=TokenPairResponse)
def refresh_token(
    payload: RefreshRequest,
    request: Request,
    svc: AuthService = Depends(_auth_service),
) -> TokenPairResponse:
    return svc.refresh_session(payload.refresh_token, ip_address=_client_ip(request))


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    dependencies=[Depends(rate_limit(5, 60))],
)
async def forgot_password(
    payload: EmailActionRequest,
    request: Request,
    svc: AuthService = Depends(_auth_service),
) -> MessageResponse:
    await svc.forgot_password(payload.email, ip_address=_client_ip(request))
    return MessageResponse(message="If an account exists for that email, a password reset link has been sent.")


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    svc: AuthService = Depends(_auth_service),
) -> MessageResponse:
    svc.reset_password(payload.token, payload.new_password, ip_address=_client_ip(request))
    return MessageResponse(message="Password reset successfully.")


@router.get("/me", response_model=UserSummary)
def get_me(user: User = Depends(get_current_user)) -> UserSummary:
    return UserSummary(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        email_verified=user.email_verified_at is not None,
        kyc_tier=user.kyc_tier,
        created_at=user.created_at,
    )
