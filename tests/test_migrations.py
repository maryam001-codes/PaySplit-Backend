from pathlib import Path
import runpy

from sqlalchemy import Enum
from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg

from app.models.enums import LedgerAccountType


def test_initial_ledger_seed_uses_postgresql_enum_type() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "0001_initial_schema.py"
    )
    migration = runpy.run_path(str(migration_path))

    record = {
        "id": "00000000-0000-0000-0000-000000000001",
        "user_id": None,
        "account_type": LedgerAccountType.SYSTEM_PAYIN_CLEARING.value,
        "wallet_id": None,
        "currency": "NGN",
    }
    statement = migration["_ledger_account_seed_statement"](record)
    account_type = statement.table.c.account_type.type
    sql = str(statement.compile(dialect=PGDialect_psycopg()))

    assert isinstance(account_type, Enum)
    assert account_type.name == "ledger_account_type"
    assert account_type.enums == [item.value for item in LedgerAccountType]
    assert "CAST(" in sql
    assert "AS ledger_account_type" in sql
