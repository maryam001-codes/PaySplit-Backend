import hashlib
import hmac
import json

import httpx
import pytest

from app.adapters.payments.hepaid import HePaidAdapter
from app.core.config import Settings
from app.ports.payment import (
    PaymentEventType,
    PaymentProviderError,
    TransferRecipient,
    TransferStatus,
)
TEST_BASE_URL = "https://hepaid-be-dev-14573850302.europe-west1.run.app/v1"


def _settings(**overrides: str) -> Settings:
    return Settings(
        hepaid_base_url=overrides.get("hepaid_base_url", TEST_BASE_URL),
        hepaid_secret_key=overrides.get("hepaid_secret_key", "test-secret-key"),
        hepaid_webhook_secret=overrides.get("hepaid_webhook_secret", "whsec_test"),
    )


def _envelope(data: dict[str, object]) -> dict[str, object]:
    return {"success": True, "data": data, "error": None}


def test_hepaid_verifies_timestamped_raw_body_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.adapters.payments.hepaid.time.time", lambda: 1_000_000)
    adapter = HePaidAdapter(_settings())
    body = b'{"id":"evt_1","type":"ping","data":{}}'
    signature = hmac.new(
        b"whsec_test",
        b"1000000." + body,
        hashlib.sha256,
    ).hexdigest()

    assert adapter.verify_webhook(
        headers={"HePaid-Signature": f"t=1000000,v1={signature}"},
        raw_body=body,
    )
    assert not adapter.verify_webhook(
        headers={"X-Hepaid-Signature": signature},
        raw_body=body,
    )
    assert not adapter.verify_webhook(
        headers={"HePaid-Signature": f"t=999699,v1={signature}"},
        raw_body=body,
    )


def test_hepaid_webhook_requires_its_signing_secret() -> None:
    adapter = HePaidAdapter(_settings(hepaid_webhook_secret=""))

    assert not adapter.verify_webhook(
        headers={"HePaid-Signature": "t=1000000,v1=" + "0" * 64},
        raw_body=b"{}",
    )


def test_hepaid_parses_virtual_account_credit_and_provider_event_id() -> None:
    event = HePaidAdapter(_settings()).parse_webhook(
        payload={
            "id": "evt_1",
            "type": "virtual_account.credited",
            "data": {
                "transaction": {
                    "reference": "payin_1",
                    "amountPaid": 500000,
                    "currency": "NGN",
                },
                "virtualAccount": {
                    "accounts": [{"accountNumber": "0123456789"}],
                },
            },
        }
    )

    assert event.event_id == "evt_1"
    assert event.event_type == PaymentEventType.PAYIN_CONFIRMED
    assert event.provider_tx_ref == "payin_1"
    assert event.account_number == "0123456789"
    assert event.amount_kobo == 500000
    assert event.currency == "NGN"


def test_hepaid_does_not_replace_missing_event_id_with_transaction_reference() -> None:
    event = HePaidAdapter(_settings()).parse_webhook(
        payload={
            "type": "virtual_account.credited",
            "data": {
                "transaction": {"reference": "payin_1", "amountPaid": 500000},
                "virtualAccount": {"accounts": [{"accountNumber": "0123456789"}]},
            },
        }
    )

    assert event.event_id == ""
    assert event.provider_tx_ref == "payin_1"


def test_hepaid_rejects_reversals_until_ledger_handling_exists() -> None:
    with pytest.raises(PaymentProviderError, match="reversals require ledger reconciliation"):
        HePaidAdapter(_settings()).parse_webhook(
            payload={
                "id": "evt_reverse",
                "type": "transfer.reversed",
                "data": {"reference": "transfer_1", "amount": 50000},
            }
        )


@pytest.mark.anyio
async def test_hepaid_transfer_resolves_bank_name_and_sends_idempotent_request() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/v1/banks/resolve":
            assert request.headers["Authorization"] == "Bearer test-secret-key"
            assert dict(request.url.params) == {
                "currency": "NGN",
                "bankCode": "058",
                "accountNumber": "0123456789",
            }
            return httpx.Response(
                200,
                json=_envelope(
                    {
                        "bankCode": "058",
                        "accountNumber": "0123456789",
                        "accountName": "Verified Name",
                        "bankName": "Test Bank",
                    }
                ),
            )
        if request.url.path == "/v1/transfers":
            assert request.headers["Idempotency-Key"] == "idem_1"
            assert json.loads(request.content) == {
                "reference": "idem_1",
                "amount": 100000,
                "currency": "NGN",
                "recipient": {
                    "bankCode": "058",
                    "accountNumber": "0123456789",
                    "accountName": "Verified Name",
                },
                "narration": "Split",
            }
            return httpx.Response(
                200,
                json=_envelope(
                    {
                        "reference": "idem_1",
                        "status": "Pending",
                        "amount": 100000,
                        "currency": "NGN",
                    }
                ),
            )
        return httpx.Response(404, json={"success": False, "data": None, "error": None})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = HePaidAdapter(_settings(), client=client)
        result = await adapter.initiate_transfer(
            amount_kobo=100000,
            recipient=TransferRecipient(
                name="Unverified Name",
                bank_code="058",
                account_number="0123456789",
            ),
            idempotency_key="idem_1",
            narration="Split",
        )

    assert result.status == TransferStatus.PENDING
    assert result.provider_reference == "idem_1"
    assert [request.url.path for request in requests] == [
        "/v1/banks/resolve",
        "/v1/transfers",
    ]


@pytest.mark.anyio
async def test_hepaid_transfer_status_uses_documented_reference_path_and_casing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/v1/transfers/reference_1"
        return httpx.Response(
            200,
            json=_envelope(
                {
                    "reference": "reference_1",
                    "status": "Succeeded",
                    "amount": 50000,
                    "failureReason": None,
                }
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await HePaidAdapter(_settings(), client=client).get_transfer_status(
            provider_reference="reference_1"
        )

    assert result.status == TransferStatus.SUCCESS
    assert result.amount_kobo == 50000


@pytest.mark.anyio
async def test_hepaid_does_not_send_virtual_account_request_without_identity() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: pytest.fail("No identity-less request is safe."))
    ) as client:
        adapter = HePaidAdapter(_settings(), client=client)
        with pytest.raises(PaymentProviderError, match="BVN or NIN"):
            await adapter.create_virtual_account(user_id="user_1", full_name="Test User", email="test@example.com")


@pytest.mark.anyio
async def test_hepaid_creates_virtual_account_with_identity_and_idempotency() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["idem"] = request.headers.get("Idempotency-Key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json=_envelope(
                {
                    "id": "va_123",
                    "reference": "paysplit_user_1",
                    "currency": "NGN",
                    "accountName": "PaySplit - Test User",
                    "accounts": [
                        {"bankName": "Moniepoint Microfinance Bank", "accountNumber": "6254727989", "accountName": "PaySplit - Test User"}
                    ],
                }
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await HePaidAdapter(_settings(), client=client).create_virtual_account(
            user_id="user_1", full_name="Test User", email="test@example.com", identity_type="bvn", identity_number="22222222222"
        )

    assert str(seen["path"]).endswith("/virtual-accounts")
    assert seen["idem"] == "va-user_1"
    body = seen["body"]
    assert body["identity"] == {"type": "Bvn", "number": "22222222222"}
    assert body["currency"] == "NGN" and body["customer"]["externalId"] == "user_1"
    assert result.account_number == "6254727989" and result.provider_account_ref == "va_123"
    assert result.bank_name == "Moniepoint Microfinance Bank"


@pytest.mark.anyio
async def test_hepaid_does_not_call_undocumented_deposit_simulation() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: pytest.fail("No simulation endpoint is documented."))
    ) as client:
        adapter = HePaidAdapter(_settings(), client=client)
        with pytest.raises(PaymentProviderError, match="documents no REST endpoint or dashboard flow"):
            await adapter.simulate_pay_in(
                account_number="0123456789",
                amount_kobo=10000,
                reference="payin_1",
            )
