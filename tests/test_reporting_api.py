import csv
from datetime import date, datetime, timezone
import io

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.dependencies import get_email_client, get_payment_client
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
import app.models  # noqa: F401
from app.models.kyc import VirtualAccount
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
from app.services.statement_service import next_expected_date
from app.main import create_app


class FakeEmail(EmailProvider):
    provider_name = "fake"

    async def send_email(self, *, to: str, subject: str, html_body: str, text_body=None, idempotency_key=None) -> EmailResult:
        return EmailResult(provider="fake", message_id="msg_1")


class FakePay(PaymentProvider):
    provider_name = "hepaid"

    async def create_virtual_account(self, *, user_id: str, full_name: str, email: str, bvn_or_nin_ref=None) -> VirtualAccountResult:
        raise NotImplementedError

    async def simulate_pay_in(self, *, account_number: str, amount_kobo: int, reference: str) -> PayInSimulationResult:
        raise NotImplementedError

    async def resolve_bank_account(self, *, bank_code: str, account_number: str) -> BankAccountLookupResult:
        return BankAccountLookupResult(bank_code=bank_code, account_number=account_number, account_name="Mum")

    async def initiate_transfer(self, *, amount_kobo: int, recipient: TransferRecipient, idempotency_key: str, narration: str) -> TransferResult:
        return TransferResult(
            provider="hepaid",
            provider_reference=f"prov_{idempotency_key}",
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
            event_id=str(payload["id"]),
            event_type=PaymentEventType.PAYIN_CONFIRMED,
            provider_tx_ref=str(payload["tx_ref"]),
            account_number=str(payload["account_number"]),
            amount_kobo=int(payload["amount_kobo"]),
        )


def test_next_expected_date_month_end_clamping() -> None:
    assert next_expected_date(31, today=date(2026, 2, 10)) == date(2026, 2, 28)
    assert next_expected_date(15, today=date(2026, 2, 20)) == date(2026, 3, 15)
    assert next_expected_date(None, today=date(2026, 2, 20)) is None


@pytest.fixture
def reporting_client():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    settings = Settings(jwt_secret_key="test-secret-key-at-least-32-bytes-long", min_split_amount_kobo=10_000)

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
        u1 = User(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
            password_hash=hash_password("Pass123!"),
            email_verified_at=datetime.now(timezone.utc),
            kyc_tier=1,
            expected_salary_day=25,
        )
        u2 = User(
            first_name="Bob",
            last_name="Other",
            email="bob@example.com",
            password_hash=hash_password("Pass123!"),
            email_verified_at=datetime.now(timezone.utc),
            kyc_tier=1,
        )
        db.add_all([u1, u2])
        db.flush()
        col = LedgerService(db).get_or_create_collection_account(u1.id)
        db.add(
            VirtualAccount(
                user_id=u1.id,
                ledger_account_id=col.id,
                provider="hepaid",
                provider_account_ref="va_1",
                account_number="9012345678",
                account_name="Ada Lovelace",
                bank_name="HePaid Test Bank",
            )
        )
        db.commit()
        u1_id, u2_id = u1.id, u2.id

    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_email_client] = lambda: FakeEmail()
    app.dependency_overrides[get_payment_client] = lambda: FakePay()

    h1 = {"Authorization": f"Bearer {create_access_token(user_id=u1_id, settings=settings)}"}
    h2 = {"Authorization": f"Bearer {create_access_token(user_id=u2_id, settings=settings)}"}
    with TestClient(app) as client:
        yield client, h1, h2


def test_dashboard_splits_transactions_receipts_and_csv(reporting_client) -> None:
    client, h1, h2 = reporting_client

    w1 = client.post("/api/v1/wallets", headers=h1, json={"name": "Savings", "category": "savings"}).json()["id"]
    client.post(
        "/api/v1/split-rules",
        headers=h1,
        json={
            "name": "Save 40%",
            "destination_type": "wallet",
            "wallet_id": w1,
            "allocation_method": "percentage",
            "percentage_bps": 4000,
            "priority": 1,
            "activate": True,
        },
    )

    # Trigger pay-in of 500,000 kobo -> 200,000 to wallet, 300,000 remainder
    wh = client.post(
        "/api/v1/webhooks/payments/hepaid",
        json={"id": "evt_r1", "tx_ref": "tx_r1", "account_number": "9012345678", "amount_kobo": 500_000},
        headers={"x-hepaid-signature": "valid"},
    )
    assert wh.status_code == 200
    split_id = wh.json()["split_execution_id"]

    # 1. Dashboard checks (salary not double-counted by internal allocation)
    dash = client.get("/api/v1/dashboard", headers=h1)
    assert dash.status_code == 200
    dbody = dash.json()
    assert dbody["collection_balance_kobo"] == 300_000
    assert dbody["total_wallet_balance_kobo"] == 200_000
    assert dbody["total_salary_received_kobo"] == 500_000
    assert dbody["total_allocated_kobo"] == 200_000
    assert dbody["next_expected_salary_date"] is not None

    # 2. Splits list & detail + ownership check
    assert len(client.get("/api/v1/splits", headers=h1).json()) == 1
    assert client.get(f"/api/v1/splits/{split_id}", headers=h1).status_code == 200
    assert client.get(f"/api/v1/splits/{split_id}", headers=h2).status_code == 404

    # 3. Paginated & filtered transactions
    txs = client.get("/api/v1/transactions", headers=h1)
    assert txs.status_code == 200
    assert txs.json()["total"] == 2  # 1 payin + 1 wallet allocation
    tx_id = txs.json()["items"][0]["id"]

    filtered = client.get("/api/v1/transactions?tx_type=salary_payin", headers=h1)
    assert filtered.json()["total"] == 1

    # 4. Receipt (JSON) + ownership check
    receipt = client.get(f"/api/v1/transactions/{tx_id}/receipt", headers=h1)
    assert receipt.status_code == 200
    assert receipt.json()["amount_kobo"] in {200_000, 500_000}
    assert client.get(f"/api/v1/transactions/{tx_id}/receipt", headers=h2).status_code == 404

    # 5. CSV statement export reconciles with transactions
    csv_resp = client.get("/api/v1/statements/export.csv", headers=h1)
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
    assert len(rows) == 2
    assert {int(r["amount_kobo"]) for r in rows} == {500_000, 200_000}
