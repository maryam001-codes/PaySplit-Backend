import hashlib
import hmac
import json

import httpx
import pytest

from app.adapters.payments.hepaid import HePaidAdapter
from app.core.config import Settings
from app.ports.payment import PaymentEventType, PaymentProviderError, TransferRecipient, TransferStatus


def _settings() -> Settings:
    return Settings(
        hepaid_base_url="https://hepaid-docs.tobee.dev",
        hepaid_secret_key="hp_test_placeholder",
        hepaid_webhook_secret="whsec_test",
    )


def test_hepaid_verify_webhook_hmac_sha256() -> None:
    adapter = HePaidAdapter(_settings())
    body = b'{"id":"evt_1","event":"payin.confirmed","data":{"amount":10000}}'
    sig = hmac.new(b"whsec_test", body, hashlib.sha256).hexdigest()

    assert adapter.verify_webhook(headers={"X-Hepaid-Signature": sig}, raw_body=body) is True
    assert adapter.verify_webhook(headers={"X-Hepaid-Signature": "bad_sig"}, raw_body=body) is False
    assert adapter.verify_webhook(headers={}, raw_body=body) is False


def test_hepaid_parse_webhook_payin_confirmed() -> None:
    adapter = HePaidAdapter(_settings())
    event = adapter.parse_webhook(
        payload={
            "id": "evt_1",
            "event": "payin.confirmed",
            "data": {"reference": "tx_123", "account_number": "0123456789", "amount": 500000},
        }
    )
    assert event.event_type == PaymentEventType.PAYIN_CONFIRMED
    assert event.provider_tx_ref == "tx_123"
    assert event.amount_kobo == 500000


@pytest.mark.anyio
async def test_hepaid_adapter_mock_transport_calls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/virtual-accounts":
            return httpx.Response(
                200,
                json={"data": {"id": "va_1", "account_number": "9000000001", "bank_name": "Test Bank"}},
            )
        if request.url.path == "/transfers":
            assert request.headers.get("Idempotency-Key") == "idem_1"
            return httpx.Response(200, json={"data": {"reference": "tr_1", "status": "pending"}})
        return httpx.Response(404, json={"message": "not found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = HePaidAdapter(_settings(), client=client)
        va = await adapter.create_virtual_account(user_id="u1", full_name="Ada", email="ada@example.com")
        assert va.account_number == "9000000001"

        tr = await adapter.initiate_transfer(
            amount_kobo=100_000,
            recipient=TransferRecipient(name="Bob", bank_code="058", account_number="0123456789"),
            idempotency_key="idem_1",
            narration="Split",
        )
        assert tr.status == TransferStatus.PENDING
        assert tr.provider_reference == "tr_1"


@pytest.mark.anyio
async def test_hepaid_missing_secret_raises_provider_error() -> None:
    adapter = HePaidAdapter(Settings(hepaid_secret_key=""))
    with pytest.raises(PaymentProviderError):
        await adapter.create_virtual_account(user_id="u1", full_name="Ada", email="ada@example.com")
