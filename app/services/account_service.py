from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import VirtualAccountStatus
from app.models.kyc import VirtualAccount
from app.models.user import KycTierLimit, User
from app.ports.payment import PaymentProvider, PaymentProviderError
from app.schemas.kyc import ExpectedSalaryDateResponse, VirtualAccountResponse
from app.services.audit_service import AuditService
from app.services.ledger_service import LedgerService


def _to_va_response(va: VirtualAccount) -> VirtualAccountResponse:
    return VirtualAccountResponse(
        account_number=va.account_number,
        account_name=va.account_name,
        bank_name=va.bank_name,
        currency="NGN",
        status=va.status,
        provider=va.provider,
    )


class AccountService:
    """Manages dedicated salary collection accounts and expected salary date."""

    def __init__(self, db: Session, payment_provider: PaymentProvider) -> None:
        self._db = db
        self._payment = payment_provider
        self._ledger = LedgerService(db)
        self._audit = AuditService(db)

    async def provision_virtual_account(
        self, user: User, ip_address: str | None = None
    ) -> VirtualAccountResponse:
        existing = self._db.scalar(select(VirtualAccount).where(VirtualAccount.user_id == user.id))
        if existing is not None and existing.status == VirtualAccountStatus.ACTIVE:
            return _to_va_response(existing)

        tier_limit = self._db.get(KycTierLimit, user.kyc_tier)
        if tier_limit is not None and not tier_limit.allow_virtual_account:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your current KYC tier does not permit virtual account provisioning.",
            )

        ledger_acct = self._ledger.get_or_create_collection_account(user.id)
        try:
            res = await self._payment.create_virtual_account(
                user_id=str(user.id),
                full_name=f"{user.first_name} {user.last_name}",
                email=user.email,
            )
        except PaymentProviderError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        va = VirtualAccount(
            user_id=user.id,
            ledger_account_id=ledger_acct.id,
            provider=res.provider,
            provider_account_ref=res.provider_account_ref,
            account_number=res.account_number,
            account_name=res.account_name,
            bank_name=res.bank_name,
            status=VirtualAccountStatus.ACTIVE,
        )
        self._db.add(va)
        self._audit.log(
            action="virtual_account.provisioned",
            resource_type="virtual_account",
            actor_user_id=user.id,
            ip_address=ip_address,
            details={"provider": res.provider, "bank_name": res.bank_name},
        )
        self._db.commit()
        self._db.refresh(va)
        return _to_va_response(va)

    def get_virtual_account(self, user: User) -> VirtualAccountResponse:
        va = self._db.scalar(select(VirtualAccount).where(VirtualAccount.user_id == user.id))
        if va is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Salary collection account has not been provisioned yet.",
            )
        return _to_va_response(va)

    def set_expected_salary_date(
        self, user: User, expected_salary_day: int, ip_address: str | None = None
    ) -> ExpectedSalaryDateResponse:
        user.expected_salary_day = expected_salary_day
        self._audit.log(
            action="salary_account.expected_date_updated",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
            details={"expected_salary_day": expected_salary_day},
        )
        self._db.commit()
        return ExpectedSalaryDateResponse(expected_salary_day=expected_salary_day)
