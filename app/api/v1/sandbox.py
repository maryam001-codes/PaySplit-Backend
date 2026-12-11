import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import get_kyc_approved_user, get_payment_client
from app.db.session import get_db
from app.models.kyc import VirtualAccount
from app.models.user import User
from app.ports.payment import PaymentProvider, PaymentProviderError
from app.schemas.split import SimulatePayInRequest, SimulatePayInResponse

router = APIRouter(prefix="/api/v1/sandbox", tags=["sandbox"])


@router.post("/simulate-payin", response_model=SimulatePayInResponse)
async def simulate_pay_in(
    payload: SimulatePayInRequest,
    user: User = Depends(get_kyc_approved_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    payment_provider: PaymentProvider = Depends(get_payment_client),
) -> SimulatePayInResponse:
    if not settings.enable_sandbox_simulation or settings.app_env.lower() == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sandbox pay-in simulation is disabled in this environment.",
        )

    va = db.scalar(select(VirtualAccount).where(VirtualAccount.user_id == user.id))
    if va is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provision a salary collection account before simulating a pay-in.",
        )

    ref = payload.reference or f"sim_{uuid.uuid4().hex[:12]}"
    try:
        res = await payment_provider.simulate_pay_in(
            account_number=va.account_number,
            amount_kobo=payload.amount_kobo,
            reference=ref,
        )
    except PaymentProviderError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    return SimulatePayInResponse(
        provider=res.provider,
        provider_tx_ref=res.provider_tx_ref,
        account_number=res.account_number,
        amount_kobo=res.amount_kobo,
        status=res.status,
    )
