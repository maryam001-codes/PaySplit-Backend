from datetime import datetime, timezone
import logging
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.verification.router import RegionKycRouter
from app.core.config import Settings
from app.core.security import hash_token, mask_identifier
from app.models.enums import KycStatus
from app.models.kyc import KycVerification
from app.models.transfer import WebhookEvent
from app.models.user import User
from app.ports.email import EmailProvider, EmailProviderError
from app.ports.verification import UnsupportedRegionError, VerificationProviderError
from app.schemas.kyc import KycStartRequest, KycStatusResponse, ProfileResponse, ProfileUpdateRequest
from app.services.audit_service import AuditService

from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)


def _to_profile_response(user: User) -> ProfileResponse:
    return ProfileResponse(
        id=user.id,
        first_name=user.first_name,
        last_name=user.last_name,
        email=user.email,
        country=user.country,
        phone_number=user.phone_number,
        email_verified=user.email_verified_at is not None,
        kyc_tier=user.kyc_tier,
        expected_salary_day=user.expected_salary_day,
    )


class KycService:
    """Manages profile setup, regional KYC submission, status, and webhooks."""

    def __init__(self, db: Session, settings: Settings, email_provider: EmailProvider) -> None:
        self._db = db
        self._settings = settings
        self._email = email_provider
        self._router = RegionKycRouter(settings)
        self._audit = AuditService(db)

    def get_profile(self, user: User) -> ProfileResponse:
        return _to_profile_response(user)

    def update_profile(
        self, user: User, payload: ProfileUpdateRequest, ip_address: str | None = None
    ) -> ProfileResponse:
        user.country = payload.country
        user.phone_number = payload.phone_number
        self._audit.log(
            action="profile.updated",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
            details={"country": payload.country},
        )
        self._db.commit()
        self._db.refresh(user)
        return _to_profile_response(user)

    async def start_kyc(
        self, user: User, payload: KycStartRequest, ip_address: str | None = None
    ) -> KycStatusResponse:
        if not user.country or not user.phone_number:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Complete profile setup (country and phone number) before starting KYC.",
            )

        existing_approved = self._db.scalar(
            select(KycVerification).where(
                KycVerification.user_id == user.id,
                KycVerification.status == KycStatus.APPROVED,
            )
        )
        if existing_approved is not None:
            return KycStatusResponse(
                status=existing_approved.status,
                provider=existing_approved.provider,
                id_type=existing_approved.id_type,
                id_number_masked=existing_approved.id_number_masked,
                liveness_status=existing_approved.liveness_status,
                kyc_tier=user.kyc_tier,
                next_step="KYC is already approved.",
                updated_at=existing_approved.updated_at,
            )

        try:
            provider = self._router.for_country(user.country)
            result = await provider.start_kyc(
                user_id=str(user.id),
                country=user.country,
                id_type=payload.id_type,
                id_number=payload.id_number,
                first_name=user.first_name,
                last_name=user.last_name,
                phone_number=user.phone_number,
            )
        except UnsupportedRegionError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except VerificationProviderError as exc:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

        masked = mask_identifier(payload.id_number)
        kyc = KycVerification(
            user_id=user.id,
            provider=result.provider,
            provider_reference=result.provider_reference,
            country=user.country,
            id_type=payload.id_type,
            id_number_masked=masked,
            id_number_hash=hash_token(payload.id_number),
            status=result.status,
            liveness_status=result.liveness_status,
            raw_summary_json=result.raw_summary,
        )
        self._db.add(kyc)
        self._audit.log(
            action="kyc.started",
            resource_type="kyc_verification",
            actor_user_id=user.id,
            ip_address=ip_address,
            details={"provider": result.provider, "id_type": payload.id_type.value, "id_masked": masked},
        )
        self._db.commit()
        self._db.refresh(kyc)

        return KycStatusResponse(
            status=kyc.status,
            provider=kyc.provider,
            id_type=kyc.id_type,
            id_number_masked=kyc.id_number_masked,
            liveness_status=kyc.liveness_status,
            kyc_tier=user.kyc_tier,
            next_step=result.next_step,
            updated_at=kyc.updated_at,
        )

    def get_status(self, user: User) -> KycStatusResponse:
        latest = self._db.scalar(
            select(KycVerification)
            .where(KycVerification.user_id == user.id)
            .order_by(KycVerification.created_at.desc())
        )
        if latest is None:
            return KycStatusResponse(
                status=KycStatus.NOT_STARTED,
                kyc_tier=user.kyc_tier,
                next_step="Submit BVN or NIN to start identity verification.",
            )
        next_step = None
        if latest.status == KycStatus.PENDING_REVIEW:
            next_step = "Complete liveness check or await provider confirmation."
        elif latest.status == KycStatus.REJECTED:
            next_step = "Review rejection reason and resubmit verification."
        return KycStatusResponse(
            status=latest.status,
            provider=latest.provider,
            id_type=latest.id_type,
            id_number_masked=latest.id_number_masked,
            liveness_status=latest.liveness_status,
            rejection_reason=latest.rejection_reason,
            kyc_tier=user.kyc_tier,
            next_step=next_step,
            updated_at=latest.updated_at,
        )

    async def handle_dojah_webhook(
        self, *, headers: dict[str, str], raw_body: bytes, payload: dict[str, Any]
    ) -> dict[str, str]:
        adapter = self._router.for_country("NG")
        valid = adapter.verify_webhook(headers=headers, raw_body=raw_body)
        if not valid:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid KYC webhook signature.")

        event = adapter.parse_webhook(payload=payload)
        existing_evt = self._db.scalar(
            select(WebhookEvent).where(
                WebhookEvent.provider == adapter.provider_name,
                WebhookEvent.event_id == event.event_id,
            )
        )
        if existing_evt is not None:
            return {"status": "already_processed"}

        webhook_row = WebhookEvent(
            provider=adapter.provider_name,
            event_id=event.event_id,
            event_type=f"kyc.{event.status.value}",
            signature_valid=True,
            payload_json=event.raw_summary,
        )
        self._db.add(webhook_row)

        kyc = self._db.scalar(
            select(KycVerification).where(KycVerification.provider_reference == event.provider_reference)
        )
        if kyc is None:
            webhook_row.processing_error = "KYC reference not found."
            self._db.commit()
            return {"status": "ignored_unknown_reference"}

        user = self._db.get(User, kyc.user_id)
        if kyc.status != KycStatus.APPROVED:
            kyc.status = event.status
            kyc.liveness_status = event.liveness_status
            kyc.rejection_reason = event.rejection_reason
            if event.status == KycStatus.APPROVED and user is not None and user.kyc_tier < 1:
                user.kyc_tier = 1

        webhook_row.processed_at = datetime.now(timezone.utc)
        self._audit.log(
            action="kyc.webhook_updated",
            resource_type="kyc_verification",
            actor_user_id=kyc.user_id,
            resource_id=kyc.id,
            details={"status": kyc.status.value, "liveness_status": kyc.liveness_status},
        )
        self._db.commit()

        if user is not None and kyc.status in {KycStatus.APPROVED, KycStatus.REJECTED}:
            NotificationService(self._db).notify(
                user.id,
                type=f"kyc.{kyc.status.value}",
                title=f"Identity verification {kyc.status.value}",
                body=(
                    "You can now receive salary and disburse funds."
                    if kyc.status == KycStatus.APPROVED
                    else "Your verification was not approved. Please check your details and try again."
                ),
            )
            try:
                await self._email.send_email(
                    to=user.email,
                    subject=f"PaySplit KYC {kyc.status.value.title()}",
                    html_body=f"<p>Hello {user.first_name}, your identity verification status is now <b>{kyc.status.value}</b>.</p>",
                    idempotency_key=f"kyc-result-{kyc.id}-{kyc.status.value}",
                )
            except EmailProviderError as exc:
                logger.warning("KYC notification email failed", extra={"extra_data": {"reason": str(exc)}})

        return {"status": "processed"}
