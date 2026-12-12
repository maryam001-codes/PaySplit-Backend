import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.db.session import normalize_database_url
import app.models  # noqa: F401
from app.models.enums import LedgerAccountType, LedgerDirection, LedgerTxType
from app.models.ledger import LedgerAccount
from app.models.user import User
from app.services.ledger_service import LedgerError, LedgerService, PostingLine
from tests.db_utils import make_test_engine


@pytest.fixture
def db_session() -> Session:
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    with factory() as session:
        yield session


def test_normalize_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RENDER", raising=False)
    assert normalize_database_url("postgres://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_database_url("postgresql://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"
    assert (
        normalize_database_url("postgresql://u:p@h:5432/db?sslmode=require")
        == "postgresql+psycopg://u:p@h:5432/db?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql+psycopg://u:p@h:5432/db?sslmode=require")
        == "postgresql+psycopg://u:p@h:5432/db?sslmode=require"
    )
    assert normalize_database_url("  postgres://u:p@h/db \n") == "postgresql+psycopg://u:p@h/db"
    # External Render hosts always need TLS.
    assert (
        normalize_database_url("postgres://u:p@dpg-x.frankfurt-postgres.render.com/db")
        == "postgresql+psycopg://u:p@dpg-x.frankfurt-postgres.render.com/db?sslmode=require"
    )
    monkeypatch.setenv("RENDER", "true")
    # Internal Render host: TLS when offered, never a hard failure.
    assert normalize_database_url("postgresql://u:p@dpg-x-a/db") == "postgresql+psycopg://u:p@dpg-x-a/db?sslmode=prefer"
    # An explicit sslmode is respected.
    assert (
        normalize_database_url("postgres://u:p@h:5432/db?sslmode=disable")
        == "postgresql+psycopg://u:p@h:5432/db?sslmode=disable"
    )
    # Special characters in the password survive normalization.
    assert normalize_database_url("postgresql://u:p%40ss@dpg-x-a/db").startswith("postgresql+psycopg://u:p%40ss@dpg-x-a/db")


def test_schema_metadata_contains_all_core_tables() -> None:
    expected = {
        "users",
        "auth_tokens",
        "kyc_tier_limits",
        "kyc_verifications",
        "virtual_accounts",
        "wallets",
        "beneficiaries",
        "split_rules",
        "incoming_credits",
        "split_executions",
        "split_execution_items",
        "transfers",
        "webhook_events",
        "audit_logs",
        "ledger_accounts",
        "ledger_transactions",
        "ledger_entries",
    }
    assert expected.issubset(set(Base.metadata.tables.keys()))


def test_ledger_service_balanced_posting_and_derived_balance(db_session: Session) -> None:
    user = User(first_name="Ada", last_name="Lovelace", email="ada@example.com", password_hash="hashed")
    db_session.add(user)
    db_session.flush()

    svc = LedgerService(db_session)
    clearing = svc.get_or_create_system_account(LedgerAccountType.SYSTEM_PAYIN_CLEARING)
    collection = svc.get_or_create_collection_account(user.id)
    wallet_acct = LedgerAccount(user_id=user.id, account_type=LedgerAccountType.USER_WALLET, currency="NGN")
    db_session.add(wallet_acct)
    db_session.flush()

    # 1. Salary pay-in of 600,000 NGN (60,000,000 kobo)
    svc.post_transaction(
        reference="PAYIN-1",
        tx_type=LedgerTxType.SALARY_PAYIN,
        idempotency_key="idem-payin-1",
        lines=[
            PostingLine(clearing.id, LedgerDirection.DEBIT, 60_000_000),
            PostingLine(collection.id, LedgerDirection.CREDIT, 60_000_000),
        ],
    )
    assert svc.get_balance_kobo(collection.id) == 60_000_000

    # 2. Duplicate idempotency_key does not double-credit
    svc.post_transaction(
        reference="PAYIN-1-DUP",
        tx_type=LedgerTxType.SALARY_PAYIN,
        idempotency_key="idem-payin-1",
        lines=[
            PostingLine(clearing.id, LedgerDirection.DEBIT, 60_000_000),
            PostingLine(collection.id, LedgerDirection.CREDIT, 60_000_000),
        ],
    )
    assert svc.get_balance_kobo(collection.id) == 60_000_000

    # 3. Allocate 200,000 NGN (20,000,000 kobo) to wallet
    svc.post_transaction(
        reference="ALLOC-1",
        tx_type=LedgerTxType.WALLET_ALLOCATION,
        idempotency_key="idem-alloc-1",
        lines=[
            PostingLine(collection.id, LedgerDirection.DEBIT, 20_000_000),
            PostingLine(wallet_acct.id, LedgerDirection.CREDIT, 20_000_000),
        ],
    )
    assert svc.get_balance_kobo(collection.id) == 40_000_000
    assert svc.get_balance_kobo(wallet_acct.id) == 20_000_000


def test_ledger_service_rejects_unbalanced_or_non_positive(db_session: Session) -> None:
    svc = LedgerService(db_session)
    a1 = svc.get_or_create_system_account(LedgerAccountType.SYSTEM_PAYIN_CLEARING)
    a2 = svc.get_or_create_system_account(LedgerAccountType.SYSTEM_PAYOUT_CLEARING)

    with pytest.raises(LedgerError, match="Unbalanced"):
        svc.post_transaction(
            reference="BAD-1",
            tx_type=LedgerTxType.WALLET_ALLOCATION,
            idempotency_key="bad-1",
            lines=[
                PostingLine(a1.id, LedgerDirection.DEBIT, 1000),
                PostingLine(a2.id, LedgerDirection.CREDIT, 999),
            ],
        )

    with pytest.raises(LedgerError, match="strictly positive"):
        svc.post_transaction(
            reference="BAD-2",
            tx_type=LedgerTxType.WALLET_ALLOCATION,
            idempotency_key="bad-2",
            lines=[
                PostingLine(a1.id, LedgerDirection.DEBIT, 0),
                PostingLine(a2.id, LedgerDirection.CREDIT, 0),
            ],
        )



def test_posted_ledger_rows_cannot_be_changed_or_deleted(db_session: Session) -> None:
    from sqlalchemy import select

    from app.models.ledger import LedgerEntry, LedgerImmutableError

    user = User(first_name="Ada", last_name="Lovelace", email="imm@example.com", password_hash="hashed")
    db_session.add(user)
    db_session.flush()
    svc = LedgerService(db_session)
    clearing = svc.get_or_create_system_account(LedgerAccountType.SYSTEM_PAYIN_CLEARING)
    collection = svc.get_or_create_collection_account(user.id)
    db_session.flush()
    svc.post_transaction(
        reference="PAYIN-IMM",
        tx_type=LedgerTxType.SALARY_PAYIN,
        idempotency_key="idem-imm",
        lines=[
            PostingLine(clearing.id, LedgerDirection.DEBIT, 1_000),
            PostingLine(collection.id, LedgerDirection.CREDIT, 1_000),
        ],
    )
    db_session.commit()

    entry = db_session.scalars(select(LedgerEntry)).first()
    entry.amount_kobo = 1
    with pytest.raises(LedgerImmutableError):
        db_session.flush()
    db_session.rollback()

    db_session.delete(db_session.scalars(select(LedgerEntry)).first())
    with pytest.raises(LedgerImmutableError):
        db_session.flush()
    db_session.rollback()
    assert svc.get_balance_kobo(collection.id) == 1_000
