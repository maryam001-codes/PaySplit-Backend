from app.models.enums import KycStatus
from app.ports.verification import KycSessionResult, NormalizedKycEvent


def test_kyc_session_result_defaults() -> None:
    res = KycSessionResult(
        provider="dojah",
        provider_reference="ref_1",
        status=KycStatus.IN_PROGRESS,
        liveness_status="pending",
    )
    assert res.raw_summary == {}


def test_normalized_kyc_event() -> None:
    evt = NormalizedKycEvent(
        provider="dojah",
        event_id="evt_1",
        provider_reference="ref_1",
        status=KycStatus.APPROVED,
        liveness_status="passed",
    )
    assert evt.status == KycStatus.APPROVED
