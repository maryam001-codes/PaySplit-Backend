import hashlib
import hmac

import httpx
import pytest

from app.adapters.verification.dojah import DojahAdapter
from app.adapters.verification.router import RegionKycRouter
from app.core.config import Settings
from app.models.enums import KycIdType, KycStatus
from app.ports.verification import UnsupportedRegionError, VerificationProviderError


def _settings() -> Settings:
    return Settings(
        dojah_base_url="https://sandbox.dojah.io",
        dojah_app_id="app_test",
        dojah_secret_key="sec_test",
        dojah_webhook_secret="wh_dojah_test",
    )


def test_region_kyc_router() -> None:
    router = RegionKycRouter(_settings())
    provider = router.for_country("ng")
    assert provider.provider_name == "dojah"

    with pytest.raises(UnsupportedRegionError):
        router.for_country("US")


def test_dojah_verify_webhook_hmac_sha256() -> None:
    adapter = DojahAdapter(_settings())
    body = b'{"reference_id":"ref_1","verification_status":"completed"}'
    sig = hmac.new(b"wh_dojah_test", body, hashlib.sha256).hexdigest()

    assert adapter.verify_webhook(headers={"x-dojah-signature": sig}, raw_body=body) is True
    assert adapter.verify_webhook(headers={"x-dojah-signature": "invalid"}, raw_body=body) is False


def test_dojah_parse_webhook_requires_liveness_for_approval() -> None:
    adapter = DojahAdapter(_settings())
    approved = adapter.parse_webhook(
        payload={"reference_id": "ref_1", "verification_status": "completed", "data": {"liveness": {"status": "passed"}}}
    )
    assert approved.status == KycStatus.APPROVED

    pending = adapter.parse_webhook(
        payload={"reference_id": "ref_1", "verification_status": "completed", "data": {"liveness": {"status": "pending"}}}
    )
    assert pending.status == KycStatus.PENDING_REVIEW


@pytest.mark.anyio
async def test_dojah_start_kyc_bvn_and_nin() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["AppId"] == "app_test"
        assert request.headers["Authorization"] == "sec_test"
        if request.url.path == "/api/v1/kyc/bvn":
            return httpx.Response(200, json={"entity": {"bvn": "22222222222", "first_name": "Ada"}})
        if request.url.path == "/api/v1/kyc/nin":
            return httpx.Response(200, json={"entity": {"nin": "70123456789", "first_name": "Ada"}})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = DojahAdapter(_settings(), client=client)
        res_bvn = await adapter.start_kyc(
            user_id="u1",
            country="NG",
            id_type=KycIdType.BVN,
            id_number="22222222222",
            first_name="Ada",
            last_name="Lovelace",
        )
        assert res_bvn.status == KycStatus.PENDING_REVIEW
        assert res_bvn.liveness_status == "pending"

        res_nin = await adapter.start_kyc(
            user_id="u1",
            country="NG",
            id_type=KycIdType.NIN,
            id_number="70123456789",
            first_name="Ada",
            last_name="Lovelace",
        )
        assert res_nin.provider == "dojah"


@pytest.mark.anyio
async def test_dojah_missing_credentials_raises() -> None:
    adapter = DojahAdapter(Settings(dojah_app_id="", dojah_secret_key=""))
    with pytest.raises(VerificationProviderError):
        await adapter.start_kyc(
            user_id="u1",
            country="NG",
            id_type=KycIdType.BVN,
            id_number="22222222222",
            first_name="Ada",
            last_name="Lovelace",
        )
