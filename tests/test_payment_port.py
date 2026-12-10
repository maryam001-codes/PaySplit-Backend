import pytest
from pydantic import ValidationError

from app.ports.payment import (
    NormalizedPaymentEvent,
    PayInSimulationResult,
    PaymentEventType,
    TransferRecipient,
    TransferResult,
    TransferStatus,
)


def test_transfer_result_rejects_non_positive_amount() -> None:
    with pytest.raises(ValidationError):
        TransferResult(
            provider="hepaid",
            provider_reference="ref_1",
            idempotency_key="idem_1",
            amount_kobo=0,
            status=TransferStatus.PENDING,
        )


def test_payin_simulation_rejects_negative_amount() -> None:
    with pytest.raises(ValidationError):
        PayInSimulationResult(
            provider="hepaid",
            provider_tx_ref="tx_1",
            account_number="0123456789",
            amount_kobo=-500,
            status="confirmed",
        )


def test_normalized_payment_event_defaults() -> None:
    event = NormalizedPaymentEvent(
        provider="hepaid",
        event_id="evt_123",
        event_type=PaymentEventType.PAYIN_CONFIRMED,
        provider_tx_ref="tx_123",
        account_number="0123456789",
        amount_kobo=60_000_000,
    )
    assert event.currency == "NGN"
    assert event.raw_summary == {}


def test_transfer_recipient_model() -> None:
    recipient = TransferRecipient(name="Ada Lovelace", bank_code="058", account_number="0123456789")
    assert recipient.bank_code == "058"
