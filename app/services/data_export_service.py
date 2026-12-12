"""Personal data export (privacy requirement: users can take their data with them).

Sensitive identifiers stay masked: bank account numbers and BVN/NIN show only
their last four digits, and secrets (password hash, tokens) are never included.
"""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import mask_identifier
from app.models.destination import Beneficiary, Wallet
from app.models.kyc import KycVerification, VirtualAccount
from app.models.notification import Notification
from app.models.split import SplitRule
from app.models.user import User
from app.services.audit_service import AuditService
from app.services.statement_service import StatementService

# Upper bound on exported transactions so one request cannot exhaust memory.
MAX_EXPORT_TRANSACTIONS = 5_000


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class DataExportService:
    def __init__(self, db: Session) -> None:
        self._db = db

    def export(self, user: User, ip_address: str | None = None) -> dict[str, Any]:
        db = self._db
        wallets = db.scalars(select(Wallet).where(Wallet.user_id == user.id).order_by(Wallet.created_at)).all()
        beneficiaries = db.scalars(
            select(Beneficiary).where(Beneficiary.user_id == user.id).order_by(Beneficiary.created_at)
        ).all()
        rules = db.scalars(select(SplitRule).where(SplitRule.user_id == user.id).order_by(SplitRule.priority)).all()
        kyc = db.scalars(
            select(KycVerification).where(KycVerification.user_id == user.id).order_by(KycVerification.created_at)
        ).all()
        va = db.scalar(select(VirtualAccount).where(VirtualAccount.user_id == user.id))
        notifications = db.scalars(
            select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at)
        ).all()
        transactions = StatementService(db).list_transactions(user, limit=MAX_EXPORT_TRANSACTIONS)

        AuditService(db).log(
            action="profile.data_exported",
            resource_type="user",
            actor_user_id=user.id,
            resource_id=user.id,
            ip_address=ip_address,
        )
        db.commit()

        return {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "currency_note": "All amounts are integer kobo (100 kobo = 1 NGN).",
            "profile": {
                "id": str(user.id),
                "first_name": user.first_name,
                "last_name": user.last_name,
                "email": user.email,
                "country": user.country,
                "phone_number": mask_identifier(user.phone_number) if user.phone_number else None,
                "email_verified_at": _iso(user.email_verified_at),
                "expected_salary_day": user.expected_salary_day,
                "kyc_tier": user.kyc_tier,
                "created_at": _iso(user.created_at),
            },
            "kyc_verifications": [
                {
                    "provider": k.provider,
                    "id_type": k.id_type.value,
                    "id_number_masked": k.id_number_masked,
                    "status": k.status.value,
                    "liveness_status": k.liveness_status,
                    "created_at": _iso(k.created_at),
                }
                for k in kyc
            ],
            "salary_account": (
                {
                    "provider": va.provider,
                    "bank_name": va.bank_name,
                    "account_name": va.account_name,
                    "account_number_masked": mask_identifier(va.account_number),
                    "status": va.status.value,
                }
                if va
                else None
            ),
            "wallets": [
                {
                    "id": str(w.id),
                    "name": w.name,
                    "category": w.category.value,
                    "target_amount_kobo": w.target_amount_kobo,
                    "deleted_at": _iso(w.deleted_at),
                    "created_at": _iso(w.created_at),
                }
                for w in wallets
            ],
            "beneficiaries": [
                {
                    "id": str(b.id),
                    "name": b.name,
                    "category": b.category.value,
                    "bank_name": b.bank_name,
                    "account_number_masked": mask_identifier(b.account_number),
                    "account_name": b.account_name,
                    "deleted_at": _iso(b.deleted_at),
                    "created_at": _iso(b.created_at),
                }
                for b in beneficiaries
            ],
            "split_rules": [
                {
                    "id": str(r.id),
                    "name": r.name,
                    "destination_type": r.destination_type.value,
                    "wallet_id": str(r.wallet_id) if r.wallet_id else None,
                    "beneficiary_id": str(r.beneficiary_id) if r.beneficiary_id else None,
                    "allocation_method": r.allocation_method.value,
                    "amount_kobo": r.amount_kobo,
                    "percentage_bps": r.percentage_bps,
                    "priority": r.priority,
                    "status": r.status.value,
                    "deleted_at": _iso(r.deleted_at),
                }
                for r in rules
            ],
            "transactions": [t.model_dump(mode="json") for t in transactions.items],
            "notifications": [
                {"type": n.type, "title": n.title, "body": n.body, "read_at": _iso(n.read_at), "created_at": _iso(n.created_at)}
                for n in notifications
            ],
        }
