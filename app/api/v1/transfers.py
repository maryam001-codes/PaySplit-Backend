import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.rate_limit import rate_limit
from app.core.dependencies import get_email_client, get_kyc_approved_user, get_payment_client, get_verified_user
from app.db.session import get_db
from app.models.user import User
from app.ports.email import EmailProvider
from app.ports.payment import PaymentProvider
from app.schemas.transfer import TransferResponse
from app.services.transfer_service import TransferService

router = APIRouter(prefix="/api/v1/transfers", tags=["transfers"])


def _transfer_service(
    db: Session = Depends(get_db),
    payment_provider: PaymentProvider = Depends(get_payment_client),
    email_provider: EmailProvider = Depends(get_email_client),
) -> TransferService:
    return TransferService(db, payment_provider, email_provider)


@router.get("", response_model=list[TransferResponse])
def list_transfers(
    user: User = Depends(get_verified_user),
    svc: TransferService = Depends(_transfer_service),
) -> list[TransferResponse]:
    return svc.list_transfers(user)


@router.get("/{transfer_id}", response_model=TransferResponse)
def get_transfer(
    transfer_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    svc: TransferService = Depends(_transfer_service),
) -> TransferResponse:
    return svc.get_transfer(user, transfer_id)


@router.post("/{transfer_id}/reconcile", response_model=TransferResponse, dependencies=[Depends(rate_limit(10, 60))])
async def reconcile_transfer(
    transfer_id: uuid.UUID,
    user: User = Depends(get_kyc_approved_user),
    svc: TransferService = Depends(_transfer_service),
) -> TransferResponse:
    svc.get_transfer(user, transfer_id)
    return await svc.reconcile_transfer(transfer_id)


@router.post("/{transfer_id}/retry", response_model=TransferResponse, dependencies=[Depends(rate_limit(5, 60))])
async def retry_transfer(
    transfer_id: uuid.UUID,
    user: User = Depends(get_kyc_approved_user),
    svc: TransferService = Depends(_transfer_service),
) -> TransferResponse:
    return await svc.retry_transfer(user, transfer_id)
