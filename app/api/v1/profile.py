from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import get_email_client, get_verified_user
from app.core.rate_limit import rate_limit
from app.db.session import get_db
from app.models.user import User
from app.ports.email import EmailProvider
from app.schemas.kyc import KycStartRequest, KycStatusResponse, ProfileResponse, ProfileUpdateRequest
from app.services.kyc_service import KycService

router = APIRouter(prefix="/api/v1", tags=["profile-kyc"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _kyc_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    email_provider: EmailProvider = Depends(get_email_client),
) -> KycService:
    return KycService(db, settings, email_provider)


@router.get("/profile", response_model=ProfileResponse)
def get_profile(
    user: User = Depends(get_verified_user),
    svc: KycService = Depends(_kyc_service),
) -> ProfileResponse:
    return svc.get_profile(user)


@router.patch("/profile", response_model=ProfileResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: KycService = Depends(_kyc_service),
) -> ProfileResponse:
    return svc.update_profile(user, payload, ip_address=_client_ip(request))


@router.post(
    "/kyc/start",
    response_model=KycStatusResponse,
    dependencies=[Depends(rate_limit(5, 60))],
)
async def start_kyc(
    payload: KycStartRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: KycService = Depends(_kyc_service),
) -> KycStatusResponse:
    return await svc.start_kyc(user, payload, ip_address=_client_ip(request))


@router.get("/kyc/status", response_model=KycStatusResponse)
def get_kyc_status(
    user: User = Depends(get_verified_user),
    svc: KycService = Depends(_kyc_service),
) -> KycStatusResponse:
    return svc.get_status(user)
