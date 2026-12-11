from datetime import datetime, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.dependencies import get_payment_client
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
import app.models  # noqa: F401
from app.models.user import User
from app.ports.payment import (
    BankAccountLookupResult,
    NormalizedPaymentEvent,
    NormalizedTransferStatus,
    PayInSimulationResult,
    PaymentProvider,
    PaymentProviderError,
    TransferRecipient,
    TransferResult,
    VirtualAccountResult,
)
from app.main import create_app


class FakeLookupPaymentProvider(PaymentProvider):
    provider_name = "fake_pay"

    async def create_virtual_account(self, *, user_id: str, full_name: str, email: str, bvn_or_nin_ref=None) -> VirtualAccountResult:
        raise NotImplementedError

    async def simulate_pay_in(self, *, account_number: str, amount_kobo: int, reference: str) -> PayInSimulationResult:
        raise NotImplementedError

    async def resolve_bank_account(self, *, bank_code: str, account_number: str) -> BankAccountLookupResult:
        if account_number == "0000000000":
            raise PaymentProviderError("Invalid account number")
        return BankAccountLookupResult(bank_code=bank_code, account_number=account_number, account_name="MAMA ADA")

    async def initiate_transfer(self, *, amount_kobo: int, recipient: TransferRecipient, idempotency_key: str, narration: str) -> TransferResult:
        raise NotImplementedError

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        raise NotImplementedError

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        return True

    def parse_webhook(self, *, payload: dict) -> NormalizedPaymentEvent:
        raise NotImplementedError


@pytest.fixture
def beneficiary_client():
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
        )
        db.add(u1)
        db.commit()
        u1_id = u1.id

    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_payment_client] = lambda: FakeLookupPaymentProvider()

    headers = {"Authorization": f"Bearer {create_access_token(user_id=u1_id, settings=settings)}"}
    with TestClient(app) as client:
        yield client, headers


def test_beneficiary_crud_and_account_masking(beneficiary_client) -> None:
    client, headers = beneficiary_client

    bad = client.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={
            "name": "Bad Account",
            "category": "family",
            "bank_code": "058",
            "bank_name": "GTBank",
            "account_number": "0000000000",
        },
    )
    assert bad.status_code == 400

    resp = client.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={
            "name": "Mum",
            "category": "family",
            "bank_code": "058",
            "bank_name": "GTBank",
            "account_number": "0123456789",
            "narration": "Monthly support",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["account_name"] == "MAMA ADA"
    assert data["account_number_masked"] == "******6789"
    assert "0123456789" not in str(data)

    bid = data["id"]
    listed = client.get("/api/v1/beneficiaries", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    deleted = client.delete(f"/api/v1/beneficiaries/{bid}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/beneficiaries/{bid}", headers=headers).status_code == 404
