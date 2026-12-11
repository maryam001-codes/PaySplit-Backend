import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_payment_client, get_verified_user
from app.db.session import get_db
from app.models.user import User
from app.ports.payment import PaymentProvider
from app.schemas.beneficiary import (
    BeneficiaryCreateRequest,
    BeneficiaryResponse,
    BeneficiaryUpdateRequest,
)
from app.services.beneficiary_service import BeneficiaryService

router = APIRouter(prefix="/api/v1/beneficiaries", tags=["beneficiaries"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _beneficiary_service(
    db: Session = Depends(get_db),
    payment_provider: PaymentProvider = Depends(get_payment_client),
) -> BeneficiaryService:
    return BeneficiaryService(db, payment_provider)


@router.post("", response_model=BeneficiaryResponse, status_code=status.HTTP_201_CREATED)
async def create_beneficiary(
    payload: BeneficiaryCreateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: BeneficiaryService = Depends(_beneficiary_service),
) -> BeneficiaryResponse:
    return await svc.create_beneficiary(user, payload, ip_address=_client_ip(request))


@router.get("", response_model=list[BeneficiaryResponse])
def list_beneficiaries(
    user: User = Depends(get_verified_user),
    svc: BeneficiaryService = Depends(_beneficiary_service),
) -> list[BeneficiaryResponse]:
    return svc.list_beneficiaries(user)


@router.get("/{beneficiary_id}", response_model=BeneficiaryResponse)
def get_beneficiary(
    beneficiary_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    svc: BeneficiaryService = Depends(_beneficiary_service),
) -> BeneficiaryResponse:
    return svc.get_beneficiary(user, beneficiary_id)


@router.patch("/{beneficiary_id}", response_model=BeneficiaryResponse)
async def update_beneficiary(
    beneficiary_id: uuid.UUID,
    payload: BeneficiaryUpdateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: BeneficiaryService = Depends(_beneficiary_service),
) -> BeneficiaryResponse:
    return await svc.update_beneficiary(user, beneficiary_id, payload, ip_address=_client_ip(request))


@router.delete("/{beneficiary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_beneficiary(
    beneficiary_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: BeneficiaryService = Depends(_beneficiary_service),
) -> Response:
    svc.delete_beneficiary(user, beneficiary_id, ip_address=_client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
