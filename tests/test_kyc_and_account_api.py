from datetime import datetime, timezone
import hashlib
import hmac
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.adapters.verification.dojah import DojahAdapter
from app.core.config import Settings, get_settings
from app.core.dependencies import get_email_client, get_payment_client
from app.core.rate_limit import rate_limiter
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
import app.models  # noqa: F401
from app.models.enums import KycStatus
from app.models.transfer import AuditLog
from app.models.user import KycTierLimit, User
from app.ports.email import EmailProvider, EmailResult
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
from app.main import create_app
from tests.db_utils import make_test_engine


class FakeEmailProvider(EmailProvider):
    provider_name = "fake"

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_email(self, *, to: str, subject: str, html_body: str, text_body=None, idempotency_key=None) -> EmailResult:
        self.sent.append({"to": to, "subject": subject})
        return EmailResult(provider="fake", message_id=f"msg_{len(self.sent)}")


class FakePaymentProvider(PaymentProvider):
    provider_name = "fake_pay"

    requires_identity = False
    last_identity: dict = {}

    async def create_virtual_account(self, *, user_id: str, full_name: str, email: str, **identity) -> VirtualAccountResult:
        FakePaymentProvider.last_identity = identity
        return VirtualAccountResult(
            provider="fake_pay",
            provider_account_ref=f"va_{user_id[:8]}",
            account_number="9012345678",
            account_name=full_name,
            bank_name="PaySplit Test Bank",
        )

    async def simulate_pay_in(self, *, account_number: str, amount_kobo: int, reference: str) -> PayInSimulationResult:
        raise NotImplementedError

    async def resolve_bank_account(self, *, bank_code: str, account_number: str) -> BankAccountLookupResult:
        raise NotImplementedError

    async def initiate_transfer(self, *, amount_kobo: int, recipient: TransferRecipient, idempotency_key: str, narration: str) -> TransferResult:
        raise NotImplementedError

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        raise NotImplementedError

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        return True

    def parse_webhook(self, *, payload: dict) -> NormalizedPaymentEvent:
        raise NotImplementedError


@pytest.fixture
def kyc_client(monkeypatch: pytest.MonkeyPatch):
    rate_limiter.reset()
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    test_settings = Settings(
        jwt_secret_key="test-secret-key-at-least-32-bytes-long",
        dojah_app_id="app_test",
        dojah_secret_key="sec_test",
        dojah_webhook_secret="wh_dojah_test",
    )
    fake_email = FakeEmailProvider()
    fake_payment = FakePaymentProvider()

    with session_factory() as db:
        db.add_all(
            [
                KycTierLimit(tier=0, per_transfer_limit_kobo=0, daily_transfer_limit_kobo=0, allow_virtual_account=False, allow_disbursement=False),
                KycTierLimit(tier=1, per_transfer_limit_kobo=100_000_000, daily_transfer_limit_kobo=500_000_000, allow_virtual_account=True, allow_disbursement=True),
            ]
        )
        user = User(
            first_name="Ada",
            last_name="Lovelace",
            email="ada@example.com",
            password_hash=hash_password("Password123!"),
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        db.commit()
        user_id = user.id

    async def fake_dojah_get(self, path: str, params: dict) -> dict:
        return {"reference_id": "dojah_ref_123", "first_name": "Ada"}

    monkeypatch.setattr(DojahAdapter, "_get", fake_dojah_get)

    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_email_client] = lambda: fake_email
    app.dependency_overrides[get_payment_client] = lambda: fake_payment

    token = create_access_token(user_id=user_id, settings=test_settings)
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        yield client, headers, test_settings, fake_email, session_factory


def test_profile_kyc_webhook_and_virtual_account_flow(kyc_client) -> None:
    client, headers, test_settings, fake_email, session_factory = kyc_client

    # 1. Provisioning blocked before KYC approval
    blocked = client.post("/api/v1/salary-account/provision", headers=headers)
    assert blocked.status_code == 403

    # 2. Update profile (Nigeria + phone)
    prof = client.patch(
        "/api/v1/profile",
        headers=headers,
        json={"country": "NG", "phone_number": "08012345678"},
    )
    assert prof.status_code == 200
    assert prof.json()["country"] == "NG"

    # 3. Start KYC with BVN
    kyc_resp = client.post(
        "/api/v1/kyc/start",
        headers=headers,
        json={"id_type": "bvn", "id_number": "22222222222"},
    )
    assert kyc_resp.status_code == 200
    body = kyc_resp.json()
    assert body["status"] == KycStatus.PENDING_REVIEW.value
    assert body["id_number_masked"] == "*******2222"
    assert body["kyc_tier"] == 0

    # Still blocked until Dojah webhook approves liveness
    still_blocked = client.post("/api/v1/salary-account/provision", headers=headers)
    assert still_blocked.status_code == 403

    # 4. Invalid Dojah webhook signature -> 401
    webhook_payload = {
        "id": "evt_dojah_1",
        "reference_id": "dojah_ref_123",
        "verification_status": "completed",
        "data": {"liveness": {"status": "passed"}},
    }
    raw_body = json.dumps(webhook_payload).encode("utf-8")
    bad_wh = client.post("/api/v1/webhooks/kyc/dojah", content=raw_body, headers={"x-dojah-signature": "bad"})
    assert bad_wh.status_code == 401

    # 5. Valid Dojah webhook approves KYC and upgrades tier
    sig = hmac.new(test_settings.dojah_webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    good_wh = client.post("/api/v1/webhooks/kyc/dojah", content=raw_body, headers={"x-dojah-signature": sig})
    assert good_wh.status_code == 200
    assert good_wh.json()["status"] == "processed"
    assert len(fake_email.sent) == 1

    # Duplicate webhook is idempotent
    dup_wh = client.post("/api/v1/webhooks/kyc/dojah", content=raw_body, headers={"x-dojah-signature": sig})
    assert dup_wh.json()["status"] == "already_processed"

    status_resp = client.get("/api/v1/kyc/status", headers=headers)
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == KycStatus.APPROVED.value
    assert status_resp.json()["kyc_tier"] == 1

    # 6. Provision virtual salary collection account (post-KYC)
    va_resp = client.post("/api/v1/salary-account/provision", headers=headers)
    assert va_resp.status_code == 201
    assert va_resp.json()["account_number"] == "9012345678"

    # Idempotent repeat provisioning returns same account
    va_resp_2 = client.post("/api/v1/salary-account/provision", headers=headers)
    assert va_resp_2.status_code == 201
    assert va_resp_2.json()["account_number"] == "9012345678"

    # 7. Set expected salary date
    exp = client.put("/api/v1/salary-account/expected-date", headers=headers, json={"expected_salary_day": 25})
    assert exp.status_code == 200
    assert exp.json()["expected_salary_day"] == 25

    # Verify audit logs contain no raw BVN
    with session_factory() as db:
        logs = db.scalars(select(AuditLog)).all()
        assert any(log.action == "virtual_account.provisioned" for log in logs)
        for log in logs:
            if log.details_json:
                assert "22222222222" not in json.dumps(log.details_json)



def test_identity_required_provider_gets_only_the_verified_bvn(kyc_client, monkeypatch: pytest.MonkeyPatch) -> None:
    client, headers, test_settings, fake_email, session_factory = kyc_client
    monkeypatch.setattr(FakePaymentProvider, "requires_identity", True)
    client.patch("/api/v1/profile", headers=headers, json={"country": "NG", "phone_number": "08012345678"})
    client.post("/api/v1/kyc/start", headers=headers, json={"id_type": "bvn", "id_number": "22222222222"})
    raw_body = json.dumps(
        {"id": "evt_id_1", "reference_id": "dojah_ref_123", "verification_status": "completed",
         "data": {"liveness": {"status": "passed"}}}
    ).encode("utf-8")
    sig = hmac.new(test_settings.dojah_webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    assert client.post("/api/v1/webhooks/kyc/dojah", content=raw_body, headers={"x-dojah-signature": sig}).status_code == 200

    missing = client.post("/api/v1/salary-account/provision", headers=headers)
    assert missing.status_code == 400 and "BVN or NIN" in missing.json()["detail"]

    wrong_number = client.post("/api/v1/salary-account/provision", headers=headers, json={"id_type": "bvn", "id_number": "11111111111"})
    assert wrong_number.status_code == 400
    wrong_type = client.post("/api/v1/salary-account/provision", headers=headers, json={"id_type": "nin", "id_number": "22222222222"})
    assert wrong_type.status_code == 400

    ok = client.post("/api/v1/salary-account/provision", headers=headers, json={"id_type": "bvn", "id_number": "22222222222"})
    assert ok.status_code == 201
    assert FakePaymentProvider.last_identity == {"identity_type": "bvn", "identity_number": "22222222222"}
