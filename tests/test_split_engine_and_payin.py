from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.dependencies import get_email_client, get_payment_client
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
import app.models  # noqa: F401
from app.models.enums import SplitExecutionStatus, SplitItemStatus
from app.models.kyc import VirtualAccount
from app.models.ledger import LedgerAccount
from app.models.split import IncomingCredit, SplitExecution
from app.models.user import KycTierLimit, User
from app.ports.email import EmailProvider, EmailResult
from app.ports.payment import (
    BankAccountLookupResult,
    NormalizedPaymentEvent,
    NormalizedTransferStatus,
    PayInSimulationResult,
    PaymentEventType,
    PaymentProvider,
    TransferRecipient,
    TransferResult,
    TransferStatus,
    VirtualAccountResult,
)
from app.services.ledger_service import LedgerService
from app.main import create_app
from tests.db_utils import make_test_engine


class FakeEmail(EmailProvider):
    provider_name = "fake"

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_email(self, *, to: str, subject: str, html_body: str, text_body=None, idempotency_key=None) -> EmailResult:
        self.sent.append({"to": to, "subject": subject})
        return EmailResult(provider="fake", message_id=f"msg_{len(self.sent)}")


class FakePay(PaymentProvider):
    provider_name = "hepaid"

    def __init__(self) -> None:
        self.transfers: list[dict] = []

    async def create_virtual_account(self, *, user_id: str, full_name: str, email: str, bvn_or_nin_ref=None) -> VirtualAccountResult:
        return VirtualAccountResult(
            provider="hepaid",
            provider_account_ref="va_1",
            account_number="9012345678",
            account_name=full_name,
            bank_name="HePaid Test Bank",
        )

    async def simulate_pay_in(self, *, account_number: str, amount_kobo: int, reference: str) -> PayInSimulationResult:
        return PayInSimulationResult(
            provider="hepaid",
            provider_tx_ref=reference,
            account_number=account_number,
            amount_kobo=amount_kobo,
            status="confirmed",
        )

    async def resolve_bank_account(self, *, bank_code: str, account_number: str) -> BankAccountLookupResult:
        return BankAccountLookupResult(bank_code=bank_code, account_number=account_number, account_name="Mum Account")

    async def initiate_transfer(self, *, amount_kobo: int, recipient: TransferRecipient, idempotency_key: str, narration: str) -> TransferResult:
        self.transfers.append({"amount_kobo": amount_kobo, "idempotency_key": idempotency_key})
        return TransferResult(
            provider="hepaid",
            provider_reference=f"tr_{len(self.transfers)}",
            idempotency_key=idempotency_key,
            amount_kobo=amount_kobo,
            status=TransferStatus.SUCCESS,
        )

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        return NormalizedTransferStatus(provider="hepaid", provider_reference=provider_reference, status=TransferStatus.SUCCESS)

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        return headers.get("x-hepaid-signature") == "valid"

    def parse_webhook(self, *, payload: dict) -> NormalizedPaymentEvent:
        return NormalizedPaymentEvent(
            provider="hepaid",
            event_id=str(payload.get("id", "")),
            event_type=PaymentEventType.PAYIN_CONFIRMED,
            provider_tx_ref=str(payload["tx_ref"]),
            account_number=str(payload["account_number"]),
            amount_kobo=int(payload["amount_kobo"]),
        )


@pytest.fixture
def split_client():
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    settings = Settings(
        jwt_secret_key="test-secret-key-at-least-32-bytes-long",
        min_split_amount_kobo=10_000,
        enable_sandbox_simulation=True,
        app_env="development",
    )
    fake_email = FakeEmail()
    fake_pay = FakePay()

    with session_factory() as db:
        db.add(
            KycTierLimit(
                tier=1,
                per_transfer_limit_kobo=50_000_000,
                daily_transfer_limit_kobo=100_000_000,
                allow_virtual_account=True,
                allow_disbursement=True,
            )
        )
        user = User(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
            password_hash=hash_password("Pass123!"),
            email_verified_at=datetime.now(timezone.utc),
            kyc_tier=1,
        )
        db.add(user)
        db.flush()
        col_acct = LedgerService(db).get_or_create_collection_account(user.id)
        db.add(
            VirtualAccount(
                user_id=user.id,
                ledger_account_id=col_acct.id,
                provider="hepaid",
                provider_account_ref="va_1",
                account_number="9012345678",
                account_name="Ada Lovelace",
                bank_name="HePaid Test Bank",
            )
        )
        db.commit()
        user_id, col_id = user.id, col_acct.id

    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_email_client] = lambda: fake_email
    app.dependency_overrides[get_payment_client] = lambda: fake_pay

    headers = {"Authorization": f"Bearer {create_access_token(user_id=user_id, settings=settings)}"}
    with TestClient(app) as client:
        yield client, headers, settings, fake_pay, session_factory, col_id


def test_payin_webhook_split_idempotency_and_run_now(split_client) -> None:
    client, headers, settings, fake_pay, session_factory, col_id = split_client

    # Setup 2 wallets and 1 beneficiary
    w1 = client.post("/api/v1/wallets", headers=headers, json={"name": "Savings", "category": "savings"}).json()["id"]
    w2 = client.post("/api/v1/wallets", headers=headers, json={"name": "Too Big", "category": "rent"}).json()["id"]
    b1 = client.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={
            "name": "Mum",
            "category": "family",
            "bank_code": "058",
            "bank_name": "GTBank",
            "account_number": "0123456789",
        },
    ).json()["id"]

    # Priority 1: 50% to w1; Priority 2: 200,000 kobo to b1; Priority 3: 500,000 kobo to w2 (will skip!)
    client.post(
        "/api/v1/split-rules",
        headers=headers,
        json={
            "name": "Save 50%",
            "destination_type": "wallet",
            "wallet_id": w1,
            "allocation_method": "percentage",
            "percentage_bps": 5000,
            "priority": 1,
            "activate": True,
        },
    )
    client.post(
        "/api/v1/split-rules",
        headers=headers,
        json={
            "name": "Mum 200k kobo",
            "destination_type": "beneficiary",
            "beneficiary_id": b1,
            "allocation_method": "fixed",
            "amount_kobo": 200_000,
            "priority": 2,
            "activate": True,
        },
    )
    client.post(
        "/api/v1/split-rules",
        headers=headers,
        json={
            "name": "Rent 500k kobo",
            "destination_type": "wallet",
            "wallet_id": w2,
            "allocation_method": "fixed",
            "amount_kobo": 500_000,
            "priority": 3,
            "activate": True,
        },
    )

    # 1. Invalid webhook signature -> 401
    bad = client.post("/api/v1/webhooks/payments/hepaid", json={"id": "e1"}, headers={"x-hepaid-signature": "bad"})
    assert bad.status_code == 401

    missing_event_id = {
        "tx_ref": "tx_missing_event_id",
        "account_number": "9012345678",
        "amount_kobo": 600_000,
    }
    no_event_id = client.post(
        "/api/v1/webhooks/payments/hepaid",
        json=missing_event_id,
        headers={"x-hepaid-signature": "valid"},
    )
    assert no_event_id.status_code == 400

    # 2. Valid pay-in of 600,000 kobo -> w1 gets 300,000, b1 gets 200,000, w2 skipped, remainder = 100,000
    payload = {"id": "evt_payin_1", "tx_ref": "tx_sal_1", "account_number": "9012345678", "amount_kobo": 600_000}
    wh = client.post("/api/v1/webhooks/payments/hepaid", json=payload, headers={"x-hepaid-signature": "valid"})
    assert wh.status_code == 200
    assert wh.json()["status"] == "split_executed"
    assert wh.json()["execution_status"] == SplitExecutionStatus.PARTIALLY_COMPLETED.value
    assert len(fake_pay.transfers) == 1

    # 3. Duplicate webhook (same event_id) -> already_processed, no second transfer
    dup1 = client.post("/api/v1/webhooks/payments/hepaid", json=payload, headers={"x-hepaid-signature": "valid"})
    assert dup1.json()["status"] == "already_processed"
    assert len(fake_pay.transfers) == 1

    # 4. Different event_id, same tx_ref -> already_credited, no second transfer
    payload_dup_tx = {**payload, "id": "evt_payin_1_retry"}
    dup2 = client.post("/api/v1/webhooks/payments/hepaid", json=payload_dup_tx, headers={"x-hepaid-signature": "valid"})
    assert dup2.json()["status"] == "already_credited"
    assert len(fake_pay.transfers) == 1

    # Check derived balances: w1=300,000; collection remainder=100,000
    assert client.get(f"/api/v1/wallets/{w1}", headers=headers).json()["balance_kobo"] == 300_000
    with session_factory() as db:
        assert LedgerService(db).get_balance_kobo(col_id) == 100_000

    # 5. Sandbox simulate-payin works in development
    sim = client.post("/api/v1/sandbox/simulate-payin", headers=headers, json={"amount_kobo": 50_000})
    assert sim.status_code == 200
    assert sim.json()["amount_kobo"] == 50_000

    # 6. Manual Run Now splits the remaining 100,000 kobo (50% -> 50,000 to w1; b1 & w2 skipped)
    manual = client.post("/api/v1/splits/run-now", headers=headers)
    assert manual.status_code == 200
    assert manual.json()["trigger_type"] == "manual"
    assert manual.json()["total_allocated_kobo"] == 50_000
    assert manual.json()["remainder_kobo"] == 50_000
    assert client.get(f"/api/v1/wallets/{w1}", headers=headers).json()["balance_kobo"] == 350_000


def test_split_creates_in_app_notification_and_read_flow(split_client) -> None:
    client, headers, settings, fake_pay, session_factory, col_id = split_client
    w1 = client.post("/api/v1/wallets", headers=headers, json={"name": "Savings", "category": "savings"}).json()["id"]
    client.post(
        "/api/v1/split-rules",
        headers=headers,
        json={"name": "Save 10%", "destination_type": "wallet", "wallet_id": w1,
              "allocation_method": "percentage", "percentage_bps": 1000, "priority": 1, "activate": True},
    )
    payload = {"id": "evt_n1", "tx_ref": "tx_n1", "account_number": "9012345678", "amount_kobo": 500_000}
    assert client.post("/api/v1/webhooks/payments/hepaid", json=payload, headers={"x-hepaid-signature": "valid"}).status_code == 200

    listing = client.get("/api/v1/notifications", headers=headers).json()
    assert listing["unread_count"] == 1
    item = listing["items"][0]
    assert item["type"] == "split.executed" and "50000 kobo allocated" in item["body"]

    assert client.post(f"/api/v1/notifications/{item['id']}/read", headers=headers).json()["read_at"] is not None
    assert client.get("/api/v1/notifications?unread_only=true", headers=headers).json()["items"] == []
    assert client.post("/api/v1/notifications/read-all", headers=headers).json() == {"marked_read": 0}
    # Unknown or other users' ids are indistinguishable.
    assert client.post("/api/v1/notifications/00000000-0000-0000-0000-0000000000ff/read", headers=headers).status_code == 404
    assert client.get("/api/v1/notifications").status_code == 401


def test_data_export_contains_user_data_with_masked_identifiers(split_client) -> None:
    client, headers, settings, fake_pay, session_factory, col_id = split_client
    client.post("/api/v1/wallets", headers=headers, json={"name": "Savings", "category": "savings"})
    client.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"name": "Mum", "category": "family", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"},
    )
    res = client.get("/api/v1/profile/export", headers=headers)
    assert res.status_code == 200
    assert "attachment" in res.headers["content-disposition"]
    data = res.json()
    assert data["profile"]["email"] == "ada@example.com"
    assert data["wallets"][0]["name"] == "Savings"
    assert data["beneficiaries"][0]["account_number_masked"] == "******6789"
    assert data["salary_account"]["account_number_masked"] == "******5678"
    raw = res.text
    assert "0123456789" not in raw and "9012345678" not in raw and "password" not in raw
    assert client.get("/api/v1/profile/export").status_code == 401
