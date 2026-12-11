from datetime import datetime, timedelta, timezone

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
from app.models.enums import (
    IncomingCreditStatus,
    LedgerDirection,
    LedgerTxType,
    OutboundTransferStatus,
    SplitExecutionStatus,
)
from app.models.kyc import VirtualAccount
from app.models.split import IncomingCredit, SplitExecution
from app.models.transfer import Transfer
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
from app.services.ledger_service import LedgerService, PostingLine
from app.workers.scheduler import run_safety_net_cycle
from app.main import create_app


class FakeEmail(EmailProvider):
    provider_name = "fake"

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_email(self, *, to: str, subject: str, html_body: str, text_body=None, idempotency_key=None) -> EmailResult:
        self.sent.append({"to": to, "subject": subject})
        return EmailResult(provider="fake", message_id=f"msg_{len(self.sent)}")


class ControllablePaymentProvider(PaymentProvider):
    provider_name = "hepaid"

    def __init__(self) -> None:
        self.initiate_status = TransferStatus.PENDING
        self.remote_status = TransferStatus.PENDING
        self.initiate_calls = 0

    async def create_virtual_account(self, *, user_id: str, full_name: str, email: str, bvn_or_nin_ref=None) -> VirtualAccountResult:
        raise NotImplementedError

    async def simulate_pay_in(self, *, account_number: str, amount_kobo: int, reference: str) -> PayInSimulationResult:
        raise NotImplementedError

    async def resolve_bank_account(self, *, bank_code: str, account_number: str) -> BankAccountLookupResult:
        return BankAccountLookupResult(bank_code=bank_code, account_number=account_number, account_name="Mum")

    async def initiate_transfer(self, *, amount_kobo: int, recipient: TransferRecipient, idempotency_key: str, narration: str) -> TransferResult:
        self.initiate_calls += 1
        return TransferResult(
            provider="hepaid",
            provider_reference=f"prov_{idempotency_key}",
            idempotency_key=idempotency_key,
            amount_kobo=amount_kobo,
            status=self.initiate_status,
        )

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        return NormalizedTransferStatus(
            provider="hepaid",
            provider_reference=provider_reference,
            status=self.remote_status,
            failure_reason="Insufficient liquidity" if self.remote_status == TransferStatus.FAILED else None,
        )

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        return headers.get("x-hepaid-signature") == "valid"

    def parse_webhook(self, *, payload: dict) -> NormalizedPaymentEvent:
        event_type = PaymentEventType(payload["event_type"])
        return NormalizedPaymentEvent(
            provider="hepaid",
            event_id=str(payload["id"]),
            event_type=event_type,
            provider_tx_ref=str(payload["tx_ref"]),
            account_number=payload.get("account_number"),
            amount_kobo=payload.get("amount_kobo"),
            failure_reason=payload.get("failure_reason"),
        )


@pytest.fixture
def transfer_env():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    settings = Settings(jwt_secret_key="test-secret-key-at-least-32-bytes-long", min_split_amount_kobo=10_000)
    fake_email = FakeEmail()
    fake_pay = ControllablePaymentProvider()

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
        col = LedgerService(db).get_or_create_collection_account(user.id)
        va = VirtualAccount(
            user_id=user.id,
            ledger_account_id=col.id,
            provider="hepaid",
            provider_account_ref="va_1",
            account_number="9012345678",
            account_name="Ada Lovelace",
            bank_name="HePaid Test Bank",
        )
        db.add(va)
        db.commit()
        user_id, col_id, va_id = user.id, col.id, va.id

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
        yield client, headers, settings, fake_pay, fake_email, session_factory, user_id, col_id, va_id


def test_transfer_webhook_reversal_and_monotonic_guard(transfer_env) -> None:
    client, headers, settings, fake_pay, fake_email, session_factory, user_id, col_id, va_id = transfer_env

    b1 = client.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"name": "Mum", "category": "family", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"},
    ).json()["id"]
    client.post(
        "/api/v1/split-rules",
        headers=headers,
        json={"name": "Mum 100k", "destination_type": "beneficiary", "beneficiary_id": b1, "allocation_method": "fixed", "amount_kobo": 100_000, "priority": 1, "activate": True},
    )

    # Pay-in leaves transfer PENDING
    payin = client.post(
        "/api/v1/webhooks/payments/hepaid",
        json={"id": "e1", "event_type": "payin.confirmed", "tx_ref": "tx_1", "account_number": "9012345678", "amount_kobo": 100_000},
        headers={"x-hepaid-signature": "valid"},
    )
    assert payin.json()["execution_status"] == SplitExecutionStatus.PENDING.value
    transfers = client.get("/api/v1/transfers", headers=headers).json()
    assert len(transfers) == 1
    tr = transfers[0]
    assert tr["status"] == OutboundTransferStatus.PENDING.value

    # Collection balance is 0 while reserved
    with session_factory() as db:
        assert LedgerService(db).get_balance_kobo(col_id) == 0

    # Transfer fails via webhook -> funds reversed back to collection account!
    fail_wh = client.post(
        "/api/v1/webhooks/payments/hepaid",
        json={"id": "e2", "event_type": "transfer.failed", "tx_ref": tr["provider_reference"], "failure_reason": "Bank timeout"},
        headers={"x-hepaid-signature": "valid"},
    )
    assert fail_wh.json()["transfer_status"] == OutboundTransferStatus.FAILED.value

    with session_factory() as db:
        assert LedgerService(db).get_balance_kobo(col_id) == 100_000

    # Late out-of-order transfer.success webhook must NOT regress finalized FAILED transfer
    late_wh = client.post(
        "/api/v1/webhooks/payments/hepaid",
        json={"id": "e3", "event_type": "transfer.success", "tx_ref": tr["provider_reference"]},
        headers={"x-hepaid-signature": "valid"},
    )
    assert late_wh.json()["status"] == "already_finalized"
    assert client.get(f"/api/v1/transfers/{tr['id']}", headers=headers).json()["status"] == OutboundTransferStatus.FAILED.value


def test_retry_reconciles_before_paying_twice(transfer_env) -> None:
    client, headers, settings, fake_pay, fake_email, session_factory, user_id, col_id, va_id = transfer_env

    b1 = client.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"name": "Mum", "category": "family", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"},
    ).json()["id"]
    client.post(
        "/api/v1/split-rules",
        headers=headers,
        json={"name": "Mum 100k", "destination_type": "beneficiary", "beneficiary_id": b1, "allocation_method": "fixed", "amount_kobo": 100_000, "priority": 1, "activate": True},
    )
    client.post(
        "/api/v1/webhooks/payments/hepaid",
        json={"id": "e10", "event_type": "payin.confirmed", "tx_ref": "tx_10", "account_number": "9012345678", "amount_kobo": 100_000},
        headers={"x-hepaid-signature": "valid"},
    )
    tr_id = client.get("/api/v1/transfers", headers=headers).json()[0]["id"]
    assert fake_pay.initiate_calls == 1

    # Provider actually settled it, even though local DB still shows PENDING
    fake_pay.remote_status = TransferStatus.SUCCESS
    retry_resp = client.post(f"/api/v1/transfers/{tr_id}/retry", headers=headers)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == OutboundTransferStatus.SUCCESS.value
    # Reconcile caught it; initiate_transfer was NOT called a second time!
    assert fake_pay.initiate_calls == 1


@pytest.mark.anyio
async def test_safety_net_scheduler_recovers_credit_and_reconciles(transfer_env) -> None:
    client, headers, settings, fake_pay, fake_email, session_factory, user_id, col_id, va_id = transfer_env

    b1 = client.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"name": "Mum", "category": "family", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"},
    ).json()["id"]
    client.post(
        "/api/v1/split-rules",
        headers=headers,
        json={"name": "Mum 100k", "destination_type": "beneficiary", "beneficiary_id": b1, "allocation_method": "fixed", "amount_kobo": 100_000, "priority": 1, "activate": True},
    )

    # Seed a confirmed IncomingCredit that has no SplitExecution yet (simulating missed webhook processing)
    with session_factory() as db:
        ledger = LedgerService(db)
        clearing = ledger.get_or_create_system_account(ledger._db.query(User).first() and __import__("app.models.enums", fromlist=["LedgerAccountType"]).LedgerAccountType.SYSTEM_PAYIN_CLEARING)
        ltx = ledger.post_transaction(
            reference="MISSED-1",
            tx_type=LedgerTxType.SALARY_PAYIN,
            idempotency_key="missed-payin-1",
            lines=[
                PostingLine(clearing.id, LedgerDirection.DEBIT, 100_000),
                PostingLine(col_id, LedgerDirection.CREDIT, 100_000),
            ],
        )
        db.add(
            IncomingCredit(
                user_id=user_id,
                virtual_account_id=va_id,
                provider="hepaid",
                provider_tx_ref="missed_tx_1",
                amount_kobo=100_000,
                status=IncomingCreditStatus.CONFIRMED,
                ledger_transaction_id=ltx.id,
                confirmed_at=datetime.now(timezone.utc),
            )
        )
        db.commit()

        summary1 = await run_safety_net_cycle(
            db=db, settings=settings, payment_provider=fake_pay, email_provider=fake_email, stale_minutes=0
        )
        assert summary1.credits_processed == 1

        # Backdate transfer updated_at and reconcile via second cycle
        tr = db.scalar(select(Transfer))
        assert tr is not None
        tr.updated_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        db.commit()

        fake_pay.remote_status = TransferStatus.SUCCESS
        summary2 = await run_safety_net_cycle(
            db=db, settings=settings, payment_provider=fake_pay, email_provider=fake_email, stale_minutes=5
        )
        assert summary2.credits_processed == 0
        assert summary2.transfers_reconciled == 1
        assert db.scalar(select(SplitExecution)).status == SplitExecutionStatus.SUCCESSFUL
