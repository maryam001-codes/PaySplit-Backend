"""block UPDATE and DELETE on posted ledger rows

Revision ID: 0003_ledger_immutability
Revises: 0002_notifications
Create Date: 2026-12-12
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0003_ledger_immutability"
down_revision: Union[str, Sequence[str], None] = "0002_notifications"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("ledger_entries", "ledger_transactions")


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION paysplit_block_ledger_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% rows are immutable; post a reversing entry instead', TG_TABLE_NAME
                USING ERRCODE = 'restrict_violation';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION paysplit_block_ledger_mutation();"
        )


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_immutable ON {table};")
    op.execute("DROP FUNCTION IF EXISTS paysplit_block_ledger_mutation();")
