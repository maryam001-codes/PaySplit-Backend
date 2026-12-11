from datetime import datetime, timezone
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import mask_identifier
from app.models.destination import Beneficiary
from app.models.split import SplitRule
from app.models.user import User
from app.ports.payment import PaymentProvider, PaymentProviderError
from app.schemas.beneficiary import (
    BeneficiaryCreateRequest,
    BeneficiaryResponse,
    BeneficiaryUpdateRequest,
)
from app.services.audit_service import AuditService


class BeneficiaryService:
    """Manages external payout beneficiaries with provider bank account lookup."""

    def __init__(self, db: Session, payment_provider: PaymentProvider) -> None:
        self._db = db
        self._payment = payment_provider
        self._audit = AuditService(db)

    def _get_owned(self, user: User, beneficiary_id: uuid.UUID) -> Beneficiary:
        b = self._db.scalar(
            select(Beneficiary).where(
                Beneficiary.id == beneficiary_id,
                Beneficiary.user_id == user.id,
                Beneficiary.deleted_at.is_(None),
            )
        )
        if b is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Beneficiary not found.")
        return b

    def _linked_rule_id(self, beneficiary_id: uuid.UUID) -> uuid.UUID | None:
        return self._db.scalar(
            select(SplitRule.id).where(
                SplitRule.beneficiary_id == beneficiary_id,
                SplitRule.deleted_at.is_(None),
            )
        )

    def _to_response(self, b: Beneficiary) -> BeneficiaryResponse:
        return BeneficiaryResponse(
            id=b.id,
            name=b.name,
            category=b.category,
            bank_code=b.bank_code,
            bank_name=b.bank_name,
            account_number_masked=mask_identifier(b.account_number),
            account_name=b.account_name,
            narration=b.narration,
            linked_rule_id=self._linked_rule_id(b.id),
            created_at=b.created_at,
        )

    async def create_beneficiary(
        self, user: User, payload: BeneficiaryCreateRequest, ip_address: str | None = None
    ) -> BeneficiaryResponse:
        try:
            lookup = await self._payment.resolve_bank_account(
                bank_code=payload.bank_code.strip(),
                account_number=payload.account_number,
            )
        except PaymentProviderError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Bank account validation failed: {exc}",
            ) from exc

        b = Beneficiary(
            user_id=user.id,
            name=payload.name.strip(),
            category=payload.category,
            bank_code=payload.bank_code.strip(),
            bank_name=payload.bank_name.strip(),
            account_number=payload.account_number,
            account_name=lookup.account_name or payload.name.strip(),
            narration=payload.narration.strip() if payload.narration else None,
        )
        self._db.add(b)
        self._db.flush()
        self._audit.log(
            action="beneficiary.created",
            resource_type="beneficiary",
            actor_user_id=user.id,
            resource_id=b.id,
            ip_address=ip_address,
            details={"bank_code": b.bank_code, "account_masked": mask_identifier(b.account_number)},
        )
        self._db.commit()
        self._db.refresh(b)
        return self._to_response(b)

    def list_beneficiaries(self, user: User) -> list[BeneficiaryResponse]:
        rows = self._db.scalars(
            select(Beneficiary)
            .where(Beneficiary.user_id == user.id, Beneficiary.deleted_at.is_(None))
            .order_by(Beneficiary.created_at.asc())
        ).all()
        return [self._to_response(b) for b in rows]

    def get_beneficiary(self, user: User, beneficiary_id: uuid.UUID) -> BeneficiaryResponse:
        return self._to_response(self._get_owned(user, beneficiary_id))

    async def update_beneficiary(
        self,
        user: User,
        beneficiary_id: uuid.UUID,
        payload: BeneficiaryUpdateRequest,
        ip_address: str | None = None,
    ) -> BeneficiaryResponse:
        b = self._get_owned(user, beneficiary_id)
        bank_changed = False
        if payload.name is not None:
            b.name = payload.name.strip()
        if payload.category is not None:
            b.category = payload.category
        if payload.bank_code is not None and payload.bank_code.strip() != b.bank_code:
            b.bank_code = payload.bank_code.strip()
            bank_changed = True
        if payload.bank_name is not None:
            b.bank_name = payload.bank_name.strip()
        if payload.account_number is not None and payload.account_number != b.account_number:
            b.account_number = payload.account_number
            bank_changed = True
        if payload.narration is not None:
            b.narration = payload.narration.strip()

        if bank_changed:
            try:
                lookup = await self._payment.resolve_bank_account(
                    bank_code=b.bank_code, account_number=b.account_number
                )
                if lookup.account_name:
                    b.account_name = lookup.account_name
            except PaymentProviderError as exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Bank account revalidation failed: {exc}",
                ) from exc

        self._audit.log(
            action="beneficiary.updated",
            resource_type="beneficiary",
            actor_user_id=user.id,
            resource_id=b.id,
            ip_address=ip_address,
        )
        self._db.commit()
        self._db.refresh(b)
        return self._to_response(b)

    def delete_beneficiary(
        self, user: User, beneficiary_id: uuid.UUID, ip_address: str | None = None
    ) -> None:
        b = self._get_owned(user, beneficiary_id)
        b.deleted_at = datetime.now(timezone.utc)
        self._audit.log(
            action="beneficiary.deleted",
            resource_type="beneficiary",
            actor_user_id=user.id,
            resource_id=b.id,
            ip_address=ip_address,
        )
        self._db.commit()
