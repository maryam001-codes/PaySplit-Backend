from datetime import datetime, timezone
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.destination import Beneficiary, Wallet
from app.models.enums import AllocationMethod, DestinationType, SplitRuleStatus
from app.models.split import SplitRule
from app.models.user import User
from app.schemas.rule import (
    SplitPreviewItem,
    SplitPreviewResponse,
    SplitRuleCreateRequest,
    SplitRuleResponse,
    SplitRuleUpdateRequest,
)
from app.services.audit_service import AuditService
from app.services.split_math import RuleInput, simulate_split_plan


def _to_response(rule: SplitRule) -> SplitRuleResponse:
    return SplitRuleResponse(
        id=rule.id,
        name=rule.name,
        destination_type=rule.destination_type,
        wallet_id=rule.wallet_id,
        beneficiary_id=rule.beneficiary_id,
        allocation_method=rule.allocation_method,
        amount_kobo=rule.amount_kobo,
        percentage_bps=rule.percentage_bps,
        priority=rule.priority,
        status=rule.status,
        created_at=rule.created_at,
    )


class SplitRuleService:
    """Manages split rule configuration, validation, activation, and previews."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._audit = AuditService(db)

    def _get_owned_rule(self, user: User, rule_id: uuid.UUID) -> SplitRule:
        rule = self._db.scalar(
            select(SplitRule).where(
                SplitRule.id == rule_id,
                SplitRule.user_id == user.id,
                SplitRule.deleted_at.is_(None),
            )
        )
        if rule is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Split rule not found.")
        return rule

    def _validate_destination_owned_and_unused(self, user: User, payload: SplitRuleCreateRequest) -> None:
        if payload.destination_type == DestinationType.WALLET:
            wallet = self._db.scalar(
                select(Wallet).where(
                    Wallet.id == payload.wallet_id,
                    Wallet.user_id == user.id,
                    Wallet.deleted_at.is_(None),
                )
            )
            if wallet is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Destination wallet not found.")
            existing = self._db.scalar(
                select(SplitRule.id).where(
                    SplitRule.wallet_id == payload.wallet_id,
                    SplitRule.deleted_at.is_(None),
                )
            )
        else:
            ben = self._db.scalar(
                select(Beneficiary).where(
                    Beneficiary.id == payload.beneficiary_id,
                    Beneficiary.user_id == user.id,
                    Beneficiary.deleted_at.is_(None),
                )
            )
            if ben is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Destination beneficiary not found.")
            existing = self._db.scalar(
                select(SplitRule.id).where(
                    SplitRule.beneficiary_id == payload.beneficiary_id,
                    SplitRule.deleted_at.is_(None),
                )
            )

        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This destination already has a split rule. Reconfigure the existing rule instead.",
            )

    def _check_active_percentage_cap(
        self,
        user: User,
        *,
        candidate_bps: int,
        exclude_rule_id: uuid.UUID | None = None,
    ) -> None:
        stmt = select(func.coalesce(func.sum(SplitRule.percentage_bps), 0)).where(
            SplitRule.user_id == user.id,
            SplitRule.deleted_at.is_(None),
            SplitRule.status == SplitRuleStatus.ACTIVE,
            SplitRule.allocation_method == AllocationMethod.PERCENTAGE,
        )
        if exclude_rule_id is not None:
            stmt = stmt.where(SplitRule.id != exclude_rule_id)
        existing_bps = int(self._db.scalar(stmt) or 0)
        if existing_bps + candidate_bps > 10000:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Total active percentage rules cannot exceed 100%.",
            )

    def create_rule(
        self, user: User, payload: SplitRuleCreateRequest, ip_address: str | None = None
    ) -> SplitRuleResponse:
        if payload.activate and user.kyc_tier < 1:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="KYC approval is required before activating a split rule.",
            )

        self._validate_destination_owned_and_unused(user, payload)
        if payload.activate and payload.allocation_method == AllocationMethod.PERCENTAGE:
            self._check_active_percentage_cap(user, candidate_bps=payload.percentage_bps or 0)

        rule = SplitRule(
            user_id=user.id,
            name=payload.name.strip(),
            destination_type=payload.destination_type,
            wallet_id=payload.wallet_id,
            beneficiary_id=payload.beneficiary_id,
            allocation_method=payload.allocation_method,
            amount_kobo=payload.amount_kobo,
            percentage_bps=payload.percentage_bps,
            priority=payload.priority,
            status=SplitRuleStatus.ACTIVE if payload.activate else SplitRuleStatus.DRAFT,
        )
        self._db.add(rule)
        self._db.flush()
        self._audit.log(
            action="rule.created",
            resource_type="split_rule",
            actor_user_id=user.id,
            resource_id=rule.id,
            ip_address=ip_address,
            details={"status": rule.status.value, "priority": rule.priority},
        )
        self._db.commit()
        self._db.refresh(rule)
        return _to_response(rule)

    def list_rules(self, user: User, status_filter: SplitRuleStatus | None = None) -> list[SplitRuleResponse]:
        stmt = select(SplitRule).where(SplitRule.user_id == user.id, SplitRule.deleted_at.is_(None))
        if status_filter is not None:
            stmt = stmt.where(SplitRule.status == status_filter)
        rows = self._db.scalars(stmt.order_by(SplitRule.priority.asc(), SplitRule.created_at.asc())).all()
        return [_to_response(r) for r in rows]

    def get_rule(self, user: User, rule_id: uuid.UUID) -> SplitRuleResponse:
        return _to_response(self._get_owned_rule(user, rule_id))

    def update_rule(
        self,
        user: User,
        rule_id: uuid.UUID,
        payload: SplitRuleUpdateRequest,
        ip_address: str | None = None,
    ) -> SplitRuleResponse:
        rule = self._get_owned_rule(user, rule_id)
        if payload.name is not None:
            rule.name = payload.name.strip()
        if payload.priority is not None:
            rule.priority = payload.priority

        method = payload.allocation_method or rule.allocation_method
        if method == AllocationMethod.FIXED:
            new_amount = payload.amount_kobo if payload.amount_kobo is not None else rule.amount_kobo
            if not new_amount or new_amount <= 0:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Fixed rule requires amount_kobo > 0.")
            rule.allocation_method = AllocationMethod.FIXED
            rule.amount_kobo = new_amount
            rule.percentage_bps = None
        else:
            new_bps = payload.percentage_bps if payload.percentage_bps is not None else rule.percentage_bps
            if not new_bps or new_bps <= 0 or new_bps > 10000:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Percentage rule requires percentage_bps in (0, 10000].",
                )
            if rule.status == SplitRuleStatus.ACTIVE:
                self._check_active_percentage_cap(user, candidate_bps=new_bps, exclude_rule_id=rule.id)
            rule.allocation_method = AllocationMethod.PERCENTAGE
            rule.percentage_bps = new_bps
            rule.amount_kobo = None

        self._audit.log(
            action="rule.updated",
            resource_type="split_rule",
            actor_user_id=user.id,
            resource_id=rule.id,
            ip_address=ip_address,
        )
        self._db.commit()
        self._db.refresh(rule)
        return _to_response(rule)

    def activate_rule(self, user: User, rule_id: uuid.UUID, ip_address: str | None = None) -> SplitRuleResponse:
        if user.kyc_tier < 1:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="KYC approval is required before activating a split rule.",
            )
        rule = self._get_owned_rule(user, rule_id)
        if rule.allocation_method == AllocationMethod.PERCENTAGE:
            self._check_active_percentage_cap(user, candidate_bps=rule.percentage_bps or 0, exclude_rule_id=rule.id)
        rule.status = SplitRuleStatus.ACTIVE
        self._audit.log(
            action="rule.activated",
            resource_type="split_rule",
            actor_user_id=user.id,
            resource_id=rule.id,
            ip_address=ip_address,
        )
        self._db.commit()
        self._db.refresh(rule)
        return _to_response(rule)

    def pause_rule(self, user: User, rule_id: uuid.UUID, ip_address: str | None = None) -> SplitRuleResponse:
        rule = self._get_owned_rule(user, rule_id)
        rule.status = SplitRuleStatus.PAUSED
        self._audit.log(
            action="rule.paused",
            resource_type="split_rule",
            actor_user_id=user.id,
            resource_id=rule.id,
            ip_address=ip_address,
        )
        self._db.commit()
        self._db.refresh(rule)
        return _to_response(rule)

    def delete_rule(self, user: User, rule_id: uuid.UUID, ip_address: str | None = None) -> None:
        rule = self._get_owned_rule(user, rule_id)
        rule.deleted_at = datetime.now(timezone.utc)
        self._audit.log(
            action="rule.deleted",
            resource_type="split_rule",
            actor_user_id=user.id,
            resource_id=rule.id,
            ip_address=ip_address,
        )
        self._db.commit()

    def preview_split(self, user: User, salary_amount_kobo: int) -> SplitPreviewResponse:
        active_rules = self._db.scalars(
            select(SplitRule).where(
                SplitRule.user_id == user.id,
                SplitRule.deleted_at.is_(None),
                SplitRule.status == SplitRuleStatus.ACTIVE,
            )
        ).all()
        inputs = [
            RuleInput(
                rule_id=r.id,
                name=r.name,
                destination_type=r.destination_type,
                wallet_id=r.wallet_id,
                beneficiary_id=r.beneficiary_id,
                allocation_method=r.allocation_method,
                amount_kobo=r.amount_kobo,
                percentage_bps=r.percentage_bps,
                priority=r.priority,
                created_at=r.created_at,
            )
            for r in active_rules
        ]
        plan = simulate_split_plan(rules=inputs, source_amount_kobo=salary_amount_kobo)
        return SplitPreviewResponse(
            salary_amount_kobo=plan.source_amount_kobo,
            total_allocated_kobo=plan.total_allocated_kobo,
            remainder_kobo=plan.remainder_kobo,
            items=[
                SplitPreviewItem(
                    rule_id=item.rule.rule_id,
                    rule_name=item.rule.name,
                    destination_type=item.rule.destination_type,
                    priority=item.rule.priority,
                    requested_amount_kobo=item.requested_amount_kobo,
                    available_amount_kobo=item.available_amount_kobo,
                    allocated_amount_kobo=item.allocated_amount_kobo,
                    status="skipped_insufficient_funds" if item.skipped_insufficient_funds else "would_allocate",
                )
                for item in plan.items
            ],
        )
