from datetime import datetime, timedelta, timezone
import uuid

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
from app.models.enums import AllocationMethod, DestinationType
from app.models.user import User
from app.ports.payment import (
    BankAccountLookupResult,
    NormalizedPaymentEvent,
    NormalizedTransferStatus,
    PayInSimulationResult,
    PaymentProvider,
    TransferRecipient,
    TransferResult,
    VirtualAccountResult,
)
from app.services.split_math import RuleInput, simulate_split_plan
from app.main import create_app


class FakePay(PaymentProvider):
    provider_name = "fake"

    async def create_virtual_account(self, *, user_id: str, full_name: str, email: str, bvn_or_nin_ref=None) -> VirtualAccountResult:
        raise NotImplementedError

    async def simulate_pay_in(self, *, account_number: str, amount_kobo: int, reference: str) -> PayInSimulationResult:
        raise NotImplementedError

    async def resolve_bank_account(self, *, bank_code: str, account_number: str) -> BankAccountLookupResult:
        return BankAccountLookupResult(bank_code=bank_code, account_number=account_number, account_name="Test Recipient")

    async def initiate_transfer(self, *, amount_kobo: int, recipient: TransferRecipient, idempotency_key: str, narration: str) -> TransferResult:
        raise NotImplementedError

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        raise NotImplementedError

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        return True

    def parse_webhook(self, *, payload: dict) -> NormalizedPaymentEvent:
        raise NotImplementedError


def test_split_math_floor_rounding_ties_and_insufficient_skip() -> None:
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    r1 = RuleInput(
        rule_id=uuid.uuid4(),
        name="Tithe 33.33%",
        destination_type=DestinationType.BENEFICIARY,
        wallet_id=None,
        beneficiary_id=uuid.uuid4(),
        allocation_method=AllocationMethod.PERCENTAGE,
        amount_kobo=None,
        percentage_bps=3333,
        priority=1,
        created_at=t0,
    )
    r2 = RuleInput(
        rule_id=uuid.uuid4(),
        name="Too Big Fixed",
        destination_type=DestinationType.WALLET,
        wallet_id=uuid.uuid4(),
        beneficiary_id=None,
        allocation_method=AllocationMethod.FIXED,
        amount_kobo=900,
        percentage_bps=None,
        priority=2,
        created_at=t0,
    )
    r3 = RuleInput(
        rule_id=uuid.uuid4(),
        name="Small Fixed",
        destination_type=DestinationType.WALLET,
        wallet_id=uuid.uuid4(),
        beneficiary_id=None,
        allocation_method=AllocationMethod.FIXED,
        amount_kobo=500,
        percentage_bps=None,
        priority=2,
        created_at=t0 + timedelta(seconds=1),
    )

    plan = simulate_split_plan(rules=[r3, r2, r1], source_amount_kobo=1001)
    # 1001 * 3333 // 10000 = 333 (floor). Remaining = 668.
    # r2 (900 > 668) skipped; r3 (500 <= 668) allocated. Remainder = 168.
    assert plan.items[0].allocated_amount_kobo == 333
    assert plan.items[1].skipped_insufficient_funds is True
    assert plan.items[2].allocated_amount_kobo == 500
    assert plan.total_allocated_kobo == 833
    assert plan.remainder_kobo == 168


@pytest.fixture
def rules_client():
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
        u_unverified_kyc = User(
            first_name="Unv",
            last_name="User",
            email="unv@example.com",
            password_hash=hash_password("Pass123!"),
            email_verified_at=datetime.now(timezone.utc),
            kyc_tier=0,
        )
        db.add_all([u1, u_unverified_kyc])
        db.commit()
        u1_id, u2_id = u1.id, u_unverified_kyc.id

    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_payment_client] = lambda: FakePay()

    h1 = {"Authorization": f"Bearer {create_access_token(user_id=u1_id, settings=settings)}"}
    h2 = {"Authorization": f"Bearer {create_access_token(user_id=u2_id, settings=settings)}"}

    with TestClient(app) as client:
        yield client, h1, h2


def test_split_rules_crud_validation_and_preview(rules_client) -> None:
    client, h1, h2 = rules_client

    # Unapproved KYC user can save draft rule, cannot activate
    w_unv = client.post("/api/v1/wallets", headers=h2, json={"name": "Draft Savings", "category": "savings"}).json()["id"]
    draft = client.post(
        "/api/v1/split-rules",
        headers=h2,
        json={
            "name": "Save 20%",
            "destination_type": "wallet",
            "wallet_id": w_unv,
            "allocation_method": "percentage",
            "percentage_bps": 2000,
            "priority": 1,
            "activate": False,
        },
    )
    assert draft.status_code == 201
    assert client.post(f"/api/v1/split-rules/{draft.json()['id']}/activate", headers=h2).status_code == 403

    # Approved user creates 2 wallets + 1 beneficiary
    w1 = client.post("/api/v1/wallets", headers=h1, json={"name": "Savings", "category": "savings"}).json()["id"]
    w2 = client.post("/api/v1/wallets", headers=h1, json={"name": "Rent", "category": "rent"}).json()["id"]
    b1 = client.post(
        "/api/v1/beneficiaries",
        headers=h1,
        json={
            "name": "Mum",
            "category": "family",
            "bank_code": "058",
            "bank_name": "GTBank",
            "account_number": "0123456789",
        },
    ).json()["id"]

    # Create active 60% rule for w1
    r1 = client.post(
        "/api/v1/split-rules",
        headers=h1,
        json={
            "name": "Savings 60%",
            "destination_type": "wallet",
            "wallet_id": w1,
            "allocation_method": "percentage",
            "percentage_bps": 6000,
            "priority": 1,
            "activate": True,
        },
    )
    assert r1.status_code == 201

    # Duplicate rule on same wallet -> 409
    dup = client.post(
        "/api/v1/split-rules",
        headers=h1,
        json={
            "name": "Duplicate",
            "destination_type": "wallet",
            "wallet_id": w1,
            "allocation_method": "fixed",
            "amount_kobo": 1000,
            "priority": 2,
            "activate": True,
        },
    )
    assert dup.status_code == 409

    # Over-100% active percentage -> 400
    over = client.post(
        "/api/v1/split-rules",
        headers=h1,
        json={
            "name": "Over 50%",
            "destination_type": "wallet",
            "wallet_id": w2,
            "allocation_method": "percentage",
            "percentage_bps": 5000,
            "priority": 2,
            "activate": True,
        },
    )
    assert over.status_code == 400

    # Valid fixed rule for b1
    r2 = client.post(
        "/api/v1/split-rules",
        headers=h1,
        json={
            "name": "Mum 100k",
            "destination_type": "beneficiary",
            "beneficiary_id": b1,
            "allocation_method": "fixed",
            "amount_kobo": 10_000_000,
            "priority": 2,
            "activate": True,
        },
    )
    assert r2.status_code == 201

    # Preview on 600,000 NGN (60,000,000 kobo)
    prev = client.post("/api/v1/split-rules/preview", headers=h1, json={"salary_amount_kobo": 60_000_000})
    assert prev.status_code == 200
    pbody = prev.json()
    assert pbody["total_allocated_kobo"] == 46_000_000
    assert pbody["remainder_kobo"] == 14_000_000
