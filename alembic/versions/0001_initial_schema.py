"""initial schema and seed kyc_tier_limits

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-11
"""

from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa

from app.db.base import Base
import app.models  # noqa: F401

revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    # Seed default KYC tier limits (tier 0 = unverified/blocked, tier 1 = BVN/NIN + liveness approved)
    kyc_limits = sa.table(
        "kyc_tier_limits",
        sa.column("tier", sa.SmallInteger),
        sa.column("per_transfer_limit_kobo", sa.BigInteger),
        sa.column("daily_transfer_limit_kobo", sa.BigInteger),
        sa.column("allow_virtual_account", sa.Boolean),
        sa.column("allow_disbursement", sa.Boolean),
    )
    op.bulk_insert(
        kyc_limits,
        [
            {
                "tier": 0,
                "per_transfer_limit_kobo": 0,
                "daily_transfer_limit_kobo": 0,
                "allow_virtual_account": False,
                "allow_disbursement": False,
            },
            {
                "tier": 1,
                "per_transfer_limit_kobo": 100_000_000,  # 1,000,000 NGN
                "daily_transfer_limit_kobo": 500_000_000,  # 5,000,000 NGN
                "allow_virtual_account": True,
                "allow_disbursement": True,
            },
        ],
    )

    # Seed system clearing ledger accounts
    ledger_accounts = sa.table(
        "ledger_accounts",
        sa.column("id", sa.Uuid),
        sa.column("user_id", sa.Uuid),
        sa.column("account_type", sa.String),
        sa.column("wallet_id", sa.Uuid),
        sa.column("currency", sa.String),
    )
    op.bulk_insert(
        ledger_accounts,
        [
            {
                "id": uuid.UUID("00000000-0000-0000-0000-000000000001"),
                "user_id": None,
                "account_type": "system_payin_clearing",
                "wallet_id": None,
                "currency": "NGN",
            },
            {
                "id": uuid.UUID("00000000-0000-0000-0000-000000000002"),
                "user_id": None,
                "account_type": "system_payout_clearing",
                "wallet_id": None,
                "currency": "NGN",
            },
            {
                "id": uuid.UUID("00000000-0000-0000-0000-000000000003"),
                "user_id": None,
                "account_type": "system_external_settled",
                "wallet_id": None,
                "currency": "NGN",
            },
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
