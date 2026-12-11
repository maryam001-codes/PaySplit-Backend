import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_kyc_approved_user, get_verified_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.wallet import (
    WalletCreateRequest,
    WalletDetailResponse,
    WalletMoveToSalaryRequest,
    WalletMoveToSalaryResponse,
    WalletResponse,
    WalletUpdateRequest,
)
from app.services.wallet_service import WalletService

router = APIRouter(prefix="/api/v1/wallets", tags=["wallets"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _wallet_service(db: Session = Depends(get_db)) -> WalletService:
    return WalletService(db)


@router.post("", response_model=WalletResponse, status_code=status.HTTP_201_CREATED)
def create_wallet(
    payload: WalletCreateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: WalletService = Depends(_wallet_service),
) -> WalletResponse:
    return svc.create_wallet(user, payload, ip_address=_client_ip(request))


@router.get("", response_model=list[WalletResponse])
def list_wallets(
    user: User = Depends(get_verified_user),
    svc: WalletService = Depends(_wallet_service),
) -> list[WalletResponse]:
    return svc.list_wallets(user)


@router.get("/{wallet_id}", response_model=WalletDetailResponse)
def get_wallet_detail(
    wallet_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    svc: WalletService = Depends(_wallet_service),
) -> WalletDetailResponse:
    return svc.get_wallet_detail(user, wallet_id)


@router.patch("/{wallet_id}", response_model=WalletResponse)
def update_wallet(
    wallet_id: uuid.UUID,
    payload: WalletUpdateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: WalletService = Depends(_wallet_service),
) -> WalletResponse:
    return svc.update_wallet(user, wallet_id, payload, ip_address=_client_ip(request))


@router.delete("/{wallet_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_wallet(
    wallet_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: WalletService = Depends(_wallet_service),
) -> Response:
    svc.delete_wallet(user, wallet_id, ip_address=_client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{wallet_id}/move-to-salary", response_model=WalletMoveToSalaryResponse)
def move_wallet_to_salary(
    wallet_id: uuid.UUID,
    payload: WalletMoveToSalaryRequest,
    request: Request,
    user: User = Depends(get_kyc_approved_user),
    svc: WalletService = Depends(_wallet_service),
) -> WalletMoveToSalaryResponse:
    return svc.move_to_salary_account(user, wallet_id, payload, ip_address=_client_ip(request))
