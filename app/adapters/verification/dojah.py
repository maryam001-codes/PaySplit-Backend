import hashlib
import hmac
from typing import Any
import uuid

import httpx

from app.core.config import Settings
from app.models.enums import KycIdType, KycStatus
from app.ports.verification import (
    KycSessionResult,
    NormalizedKycEvent,
    NormalizedKycResult,
    VerificationProvider,
    VerificationProviderError,
)


class DojahAdapter(VerificationProvider):
    """VerificationProvider adapter for Dojah Nigeria KYC sandbox/live API."""

    provider_name = "dojah"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._base_url = settings.dojah_base_url.rstrip("/")
        self._app_id = settings.dojah_app_id
        self._secret_key = settings.dojah_secret_key
        self._webhook_secret = settings.dojah_webhook_secret or settings.dojah_secret_key
        self._client = client

    def _headers(self) -> dict[str, str]:
        if not self._app_id or not self._secret_key:
            raise VerificationProviderError("DOJAH_APP_ID and DOJAH_SECRET_KEY must be configured.", retryable=False)
        # Dojah expects AppId and raw secret key in Authorization (without 'Bearer' prefix).
        return {
            "AppId": self._app_id,
            "Authorization": self._secret_key,
            "Content-Type": "application/json",
        }

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        headers = self._headers()
        try:
            if self._client is not None:
                resp = await self._client.get(f"{self._base_url}{path}", headers=headers, params=params)
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(f"{self._base_url}{path}", headers=headers, params=params)
        except httpx.HTTPError as exc:
            raise VerificationProviderError(f"Dojah network error: {exc}", retryable=True) from exc

        if resp.status_code >= 400:
            raise VerificationProviderError(
                f"Dojah HTTP {resp.status_code}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )
        body = resp.json()
        return body.get("entity", body) if isinstance(body, dict) else {}

    async def start_kyc(
        self,
        *,
        user_id: str,
        country: str,
        id_type: KycIdType,
        id_number: str,
        first_name: str,
        last_name: str,
        phone_number: str | None = None,
    ) -> KycSessionResult:
        if id_type == KycIdType.BVN:
            entity = await self._get("/api/v1/kyc/bvn", {"bvn": id_number})
        else:
            entity = await self._get("/api/v1/kyc/nin", {"nin": id_number})

        if not entity:
            raise VerificationProviderError("Dojah returned an empty verification entity.", retryable=False)

        ref = str(entity.get("reference_id") or f"dojah_{uuid.uuid4().hex[:12]}")
        # Initial ID lookup succeeds; liveness check completes via widget/webhook before approval.
        return KycSessionResult(
            provider=self.provider_name,
            provider_reference=ref,
            status=KycStatus.PENDING_REVIEW,
            liveness_status="pending",
            next_step="Complete liveness check via Dojah widget/session to finalize approval.",
            raw_summary={"id_type": id_type.value, "lookup_matched": True},
        )

    async def get_status(self, *, provider_reference: str) -> NormalizedKycResult:
        return NormalizedKycResult(
            provider=self.provider_name,
            provider_reference=provider_reference,
            status=KycStatus.PENDING_REVIEW,
            liveness_status="pending",
        )

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        if not self._webhook_secret:
            return False
        lowered = {k.lower(): v for k, v in headers.items()}
        signature = lowered.get("x-dojah-signature") or ""
        if not signature:
            return False
        expected = hmac.new(self._webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)

    def parse_webhook(self, *, payload: dict[str, Any]) -> NormalizedKycEvent:
        raw_status = str(payload.get("verification_status") or payload.get("status") or "").lower()
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        liveness = data.get("selfie") or data.get("liveness") or {}
        liveness_status = str(
            liveness.get("status") or payload.get("liveness_status") or ("passed" if raw_status in {"completed", "approved"} else "pending")
        ).lower()

        status_map = {
            "completed": KycStatus.APPROVED,
            "approved": KycStatus.APPROVED,
            "success": KycStatus.APPROVED,
            "pending": KycStatus.PENDING_REVIEW,
            "in_progress": KycStatus.IN_PROGRESS,
            "action_required": KycStatus.ACTION_REQUIRED,
            "failed": KycStatus.REJECTED,
            "rejected": KycStatus.REJECTED,
        }
        status = status_map.get(raw_status, KycStatus.PENDING_REVIEW)
        if status == KycStatus.APPROVED and liveness_status in {"failed", "rejected", "pending"}:
            status = KycStatus.REJECTED if liveness_status in {"failed", "rejected"} else KycStatus.PENDING_REVIEW

        ref = str(payload.get("reference_id") or data.get("reference_id") or "")
        return NormalizedKycEvent(
            provider=self.provider_name,
            event_id=str(payload.get("id") or f"{ref}:{raw_status}"),
            provider_reference=ref,
            status=status,
            liveness_status=liveness_status,
            rejection_reason=payload.get("reason") or data.get("reason"),
            raw_summary={"raw_status": raw_status, "liveness_status": liveness_status},
        )
