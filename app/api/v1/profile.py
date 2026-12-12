from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import get_email_client, get_verified_user
from app.core.rate_limit import client_ip_from_request, rate_limit
from app.db.session import get_db
from app.models.user import User
from app.ports.email import EmailProvider
from app.schemas.kyc import KycStartRequest, KycStatusResponse, ProfileResponse, ProfileUpdateRequest
from app.services.data_export_service import DataExportService
from app.services.kyc_service import KycService

router = APIRouter(prefix="/api/v1", tags=["profile-kyc"])


def _client_ip(request: Request) -> str | None:
    return client_ip_from_request(request)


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


@router.get(
    "/profile/export",
    summary="Download all personal data as JSON (identifiers masked)",
    dependencies=[Depends(rate_limit(5, 60))],
)
def export_my_data(
    request: Request,
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    data = DataExportService(db).export(user, ip_address=client_ip_from_request(request))
    return JSONResponse(
        content=data,
        headers={"Content-Disposition": 'attachment; filename="paysplit-data-export.json"', "Cache-Control": "no-store"},
    )
