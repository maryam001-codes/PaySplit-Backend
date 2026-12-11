from datetime import datetime, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
import app.models  # noqa: F401
from app.models.enums import LedgerDirection, LedgerTxType
from app.models.ledger import LedgerAccount
from app.models.user import User
from app.services.ledger_service import LedgerService, PostingLine
from app.main import create_app


@pytest.fixture
def wallet_client():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    settings = Settings(jwt_secret_key="test-secret-key-at-least-32-bytes-long")

    with session_factory() as db:
        u1 = User(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
            password_hash=hash_password("Pass123!"),
            email_verified_at=datetime.now(timezone.utc),
            kyc_tier=1,
        )
        u2 = User(
            first_name="Bob",
            last_name="Builder",
            email="bob@example.com",
            password_hash=hash_password("Pass123!"),
            email_verified_at=datetime.now(timezone.utc),
            kyc_tier=0,
        )
        db.add_all([u1, u2])
        db.commit()
        u1_id, u2_id = u1.id, u2.id

    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings

    h1 = {"Authorization": f"Bearer {create_access_token(user_id=u1_id, settings=settings)}"}
    h2 = {"Authorization": f"Bearer {create_access_token(user_id=u2_id, settings=settings)}"}

    with TestClient(app) as client:
        yield client, h1, h2, session_factory, u1_id


def test_wallet_crud_ownership_and_move_to_salary(wallet_client) -> None:
    client, h1, h2, session_factory, u1_id = wallet_client

    # Create wallet
    resp = client.post(
        "/api/v1/wallets",
        headers=h1,
        json={"name": "Emergency Fund", "category": "emergency", "target_amount_kobo": 100_000},
    )
    assert resp.status_code == 201
    wid = resp.json()["id"]

    # Ownership check: user 2 cannot view user 1's wallet
    assert client.get(f"/api/v1/wallets/{wid}", headers=h2).status_code == 404

    # Credit wallet via ledger so we can test delete guard + move-to-salary
    with session_factory() as db:
        svc = LedgerService(db)
        col = svc.get_or_create_collection_account(u1_id)
        wal_acct = db.query(LedgerAccount).filter(LedgerAccount.wallet_id == uuid_from_str(wid)).one()
        svc.post_transaction(
            reference="SEED-1",
            tx_type=LedgerTxType.WALLET_ALLOCATION,
            idempotency_key="seed-alloc-1",
            lines=[
                PostingLine(col.id, LedgerDirection.DEBIT, 50_000),
                PostingLine(wal_acct.id, LedgerDirection.CREDIT, 50_000),
            ],
        )
        db.commit()

    # Non-zero balance blocks delete -> 409
    assert client.delete(f"/api/v1/wallets/{wid}", headers=h1).status_code == 409

    # Over-balance move rejected -> 400
    assert (
        client.post(
            f"/api/v1/wallets/{wid}/move-to-salary",
            headers=h1,
            json={"amount_kobo": 60_000, "idempotency_key": "move-1"},
        ).status_code
        == 400
    )

    # Valid move-to-salary succeeds and updates progress
    move = client.post(
        f"/api/v1/wallets/{wid}/move-to-salary",
        headers=h1,
        json={"amount_kobo": 50_000, "idempotency_key": "move-2"},
    )
    assert move.status_code == 200
    assert move.json()["wallet_balance_kobo"] == 0

    # Now zero-balance wallet can be deleted
    assert client.delete(f"/api/v1/wallets/{wid}", headers=h1).status_code == 204


def uuid_from_str(val: str):
    import uuid
    return uuid.UUID(val)
