import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_email_client, get_kyc_approved_user, get_payment_client, get_verified_user
from app.db.session import get_db
from app.models.user import User
from app.ports.email import EmailProvider
from app.ports.payment import PaymentProvider
from app.schemas.split import SplitExecutionResponse
from app.services.split_engine import SplitEngine
from app.services.statement_service import StatementService

router = APIRouter(prefix="/api/v1/splits", tags=["splits"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


@router.get("", response_model=list[SplitExecutionResponse])
def list_splits(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> list[SplitExecutionResponse]:
    return StatementService(db).list_splits(user, limit=limit, offset=offset)


@router.get("/{split_id}", response_model=SplitExecutionResponse)
def get_split_detail(
    split_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> SplitExecutionResponse:
    return StatementService(db).get_split_detail(user, split_id)


@router.post("/run-now", response_model=SplitExecutionResponse)
async def run_split_now(
    request: Request,
    user: User = Depends(get_kyc_approved_user),
    db: Session = Depends(get_db),
    payment_provider: PaymentProvider = Depends(get_payment_client),
    email_provider: EmailProvider = Depends(get_email_client),
) -> SplitExecutionResponse:
    engine = SplitEngine(db, payment_provider, email_provider)
    return await engine.execute_manual(user, ip_address=_client_ip(request))
