import hashlib
import hmac

import httpx
import pytest

from app.adapters.payments.factory import get_payment_provider
from app.adapters.payments.paystack import PaystackAdapter
from app.core.config import Settings
from app.ports.payment import PaymentEventType, PaymentProviderError, TransferRecipient, TransferStatus


def _settings() -> Settings:
    return Settings(
        payment_provider="paystack",
        paystack_base_url="https://api.paystack.co",
        paystack_secret_key="sk_test_placeholder",
    )


def test_paystack_verify_webhook_hmac_sha512() -> None:
    adapter = PaystackAdapter(_settings())
    body = b'{"event":"charge.success","data":{"id":101,"reference":"ps_ref_1","amount":500000}}'
    sig = hmac.new(b"sk_test_placeholder", body, hashlib.sha512).hexdigest()

    assert adapter.verify_webhook(headers={"x-paystack-signature": sig}, raw_body=body) is True
    assert adapter.verify_webhook(headers={"x-paystack-signature": "wrong"}, raw_body=body) is False


def test_paystack_parse_webhook_charge_success() -> None:
    adapter = PaystackAdapter(_settings())
    event = adapter.parse_webhook(
        payload={
            "event": "charge.success",
            "data": {
                "id": 999,
                "reference": "ps_tx_1",
                "amount": 250000,
                "authorization": {"receiver_bank_account_number": "9988776655"},
            },
        }
    )
    assert event.event_type == PaymentEventType.PAYIN_CONFIRMED
    assert event.provider_tx_ref == "ps_tx_1"
    assert event.account_number == "9988776655"
    assert event.amount_kobo == 250000


@pytest.mark.anyio
async def test_paystack_mock_transport_flow() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/customer":
            return httpx.Response(200, json={"status": True, "data": {"customer_code": "CUS_1"}})
        if request.url.path == "/dedicated_account":
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "data": {
                        "id": 12,
                        "account_number": "9988776655",
                        "account_name": "Ada Lovelace",
                        "bank": {"name": "Test Bank"},
                    },
                },
            )
        if request.url.path == "/bank/resolve":
            return httpx.Response(
                200,
                json={"status": True, "data": {"account_number": "0123456789", "account_name": "Bob Builder"}},
            )
        if request.url.path == "/transferrecipient":
            return httpx.Response(200, json={"status": True, "data": {"recipient_code": "RCP_1"}})
        if request.url.path == "/transfer":
            return httpx.Response(200, json={"status": True, "data": {"reference": "idem_ps_1", "status": "pending"}})
        return httpx.Response(404, json={"status": False, "message": "not found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = PaystackAdapter(_settings(), client=client)
        va = await adapter.create_virtual_account(user_id="u1", full_name="Ada Lovelace", email="ada@example.com")
        assert va.account_number == "9988776655"

        lookup = await adapter.resolve_bank_account(bank_code="058", account_number="0123456789")
        assert lookup.account_name == "Bob Builder"

        tr = await adapter.initiate_transfer(
            amount_kobo=100_000,
            recipient=TransferRecipient(name="Bob Builder", bank_code="058", account_number="0123456789"),
            idempotency_key="idem_ps_1",
            narration="Split",
        )
        assert tr.status == TransferStatus.PENDING
        assert tr.provider_reference == "idem_ps_1"


def test_payment_provider_factory() -> None:
    provider = get_payment_provider(_settings())
    assert provider.provider_name == "paystack"

    with pytest.raises(PaymentProviderError):
        get_payment_provider(Settings(payment_provider="unknown"))
