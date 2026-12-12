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
from app.models.enums import LedgerAccountType
import app.models  # noqa: F401

revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ledger_account_seed_statement(record: dict[str, object]) -> sa.sql.Insert:
    account_type = sa.Enum(
        LedgerAccountType,
        name="ledger_account_type",
        values_callable=lambda enum_type: [item.value for item in enum_type],
    )
    ledger_accounts = sa.table(
        "ledger_accounts",
        sa.column("id", sa.Uuid),
        sa.column("user_id", sa.Uuid),
        sa.column("account_type", account_type),
        sa.column("wallet_id", sa.Uuid),
        sa.column("currency", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    return sa.insert(ledger_accounts).values(
        id=record["id"],
        user_id=record["user_id"],
        account_type=sa.cast(
            sa.bindparam("account_type_value", value=record["account_type"], type_=sa.String()),
            account_type,
        ),
        wallet_id=record["wallet_id"],
        currency=record["currency"],
        # The model fills created_at in Python, so a raw insert must set it.
        created_at=sa.func.now(),
    )


# Tables added by later migrations; never created here.
LATER_REVISION_TABLES = {"notifications"}


def _revision_tables() -> list[sa.Table]:
    return [table for name, table in Base.metadata.tables.items() if name not in LATER_REVISION_TABLES]


def upgrade() -> None:
    bind = op.get_bind()
    # Build only the tables that belong to this revision; later revisions
    # create their own tables explicitly.
    Base.metadata.create_all(bind=bind, tables=_revision_tables())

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
    for record in [
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000001"),
            "user_id": None,
            "account_type": LedgerAccountType.SYSTEM_PAYIN_CLEARING.value,
            "wallet_id": None,
            "currency": "NGN",
        },
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000002"),
            "user_id": None,
            "account_type": LedgerAccountType.SYSTEM_PAYOUT_CLEARING.value,
            "wallet_id": None,
            "currency": "NGN",
        },
        {
            "id": uuid.UUID("00000000-0000-0000-0000-000000000003"),
            "user_id": None,
            "account_type": LedgerAccountType.SYSTEM_EXTERNAL_SETTLED.value,
            "wallet_id": None,
            "currency": "NGN",
        },
    ]:
        op.execute(_ledger_account_seed_statement(record))


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind, tables=_revision_tables())
