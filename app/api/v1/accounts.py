from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_kyc_approved_user, get_payment_client, get_verified_user
from app.db.session import get_db
from app.models.user import User
from app.ports.payment import PaymentProvider
from app.schemas.kyc import ExpectedSalaryDateRequest, ExpectedSalaryDateResponse, VirtualAccountResponse
from app.services.account_service import AccountService

router = APIRouter(prefix="/api/v1/salary-account", tags=["salary-account"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _account_service(
    db: Session = Depends(get_db),
    payment_provider: PaymentProvider = Depends(get_payment_client),
) -> AccountService:
    return AccountService(db, payment_provider)


@router.post("/provision", response_model=VirtualAccountResponse, status_code=status.HTTP_201_CREATED)
async def provision_salary_account(
    request: Request,
    user: User = Depends(get_kyc_approved_user),
    svc: AccountService = Depends(_account_service),
) -> VirtualAccountResponse:
    return await svc.provision_virtual_account(user, ip_address=_client_ip(request))


@router.get("", response_model=VirtualAccountResponse)
def get_salary_account(
    user: User = Depends(get_verified_user),
    svc: AccountService = Depends(_account_service),
) -> VirtualAccountResponse:
    return svc.get_virtual_account(user)


@router.put("/expected-date", response_model=ExpectedSalaryDateResponse)
def set_expected_salary_date(
    payload: ExpectedSalaryDateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: AccountService = Depends(_account_service),
) -> ExpectedSalaryDateResponse:
    return svc.set_expected_salary_date(user, payload.expected_salary_day, ip_address=_client_ip(request))
