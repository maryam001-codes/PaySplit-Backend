import hashlib
import hmac
from typing import Any

import httpx

from app.core.config import Settings
from app.ports.payment import (
    BankAccountLookupResult,
    NormalizedPaymentEvent,
    NormalizedTransferStatus,
    PayInSimulationResult,
    PaymentEventType,
    PaymentProvider,
    PaymentProviderError,
    TransferRecipient,
    TransferResult,
    TransferStatus,
    VirtualAccountResult,
)


class HePaidAdapter(PaymentProvider):
    """PaymentProvider adapter for HePaid sandbox/live API.

    Note: Because https://hepaid-docs.tobee.dev/ was unreachable during planning,
    endpoint paths are provisional until verified by the live smoke test.
    """

    provider_name = "hepaid"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._base_url = settings.hepaid_base_url.rstrip("/")
        self._secret_key = settings.hepaid_secret_key
        self._webhook_secret = settings.hepaid_webhook_secret or settings.hepaid_secret_key
        self._client = client

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        if not self._secret_key:
            raise PaymentProviderError("HEPAID_SECRET_KEY is not configured.", retryable=False)
        headers = {
            "Authorization": f"Bearer {self._secret_key}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        headers = self._headers(idempotency_key=idempotency_key)
        try:
            if self._client is not None:
                resp = await self._client.request(
                    method, f"{self._base_url}{path}", headers=headers, json=json_body, params=params
                )
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.request(
                        method, f"{self._base_url}{path}", headers=headers, json=json_body, params=params
                    )
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"HePaid network error: {exc}", retryable=True) from exc

        if resp.status_code >= 400:
            raise PaymentProviderError(
                f"HePaid HTTP {resp.status_code}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        body = resp.json()
        return body.get("data", body) if isinstance(body, dict) else {}

    async def create_virtual_account(
        self,
        *,
        user_id: str,
        full_name: str,
        email: str,
        bvn_or_nin_ref: str | None = None,
    ) -> VirtualAccountResult:
        payload: dict[str, Any] = {"user_id": user_id, "account_name": full_name, "email": email}
        if bvn_or_nin_ref:
            payload["identity_reference"] = bvn_or_nin_ref
        data = await self._request("POST", "/virtual-accounts", json_body=payload)
        return VirtualAccountResult(
            provider=self.provider_name,
            provider_account_ref=str(data.get("id") or data.get("reference") or ""),
            account_number=str(data.get("account_number") or ""),
            account_name=str(data.get("account_name") or full_name),
            bank_name=str(data.get("bank_name") or "HePaid Test Bank"),
        )

    async def simulate_pay_in(
        self,
        *,
        account_number: str,
        amount_kobo: int,
        reference: str,
    ) -> PayInSimulationResult:
        data = await self._request(
            "POST",
            "/virtual-accounts/simulate-payin",
            json_body={
                "account_number": account_number,
                "amount": amount_kobo,
                "currency": "NGN",
                "reference": reference,
            },
            idempotency_key=reference,
        )
        return PayInSimulationResult(
            provider=self.provider_name,
            provider_tx_ref=str(data.get("reference") or reference),
            account_number=str(data.get("account_number") or account_number),
            amount_kobo=int(data.get("amount") or amount_kobo),
            status=str(data.get("status") or "confirmed"),
        )

    async def resolve_bank_account(
        self,
        *,
        bank_code: str,
        account_number: str,
    ) -> BankAccountLookupResult:
        data = await self._request(
            "GET",
            "/banks/resolve",
            params={"bank_code": bank_code, "account_number": account_number},
        )
        return BankAccountLookupResult(
            bank_code=bank_code,
            account_number=str(data.get("account_number") or account_number),
            account_name=str(data.get("account_name") or ""),
        )

    async def initiate_transfer(
        self,
        *,
        amount_kobo: int,
        recipient: TransferRecipient,
        idempotency_key: str,
        narration: str,
    ) -> TransferResult:
        data = await self._request(
            "POST",
            "/transfers",
            json_body={
                "amount": amount_kobo,
                "currency": "NGN",
                "bank_code": recipient.bank_code,
                "account_number": recipient.account_number,
                "account_name": recipient.name,
                "narration": narration,
                "reference": idempotency_key,
            },
            idempotency_key=idempotency_key,
        )
        raw_status = str(data.get("status") or "pending").lower()
        status = TransferStatus(raw_status) if raw_status in TransferStatus._value2member_map_ else TransferStatus.PENDING
        return TransferResult(
            provider=self.provider_name,
            provider_reference=str(data.get("reference") or data.get("id") or idempotency_key),
            idempotency_key=idempotency_key,
            amount_kobo=amount_kobo,
            status=status,
            failure_reason=data.get("failure_reason"),
        )

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        data = await self._request("GET", f"/transfers/{provider_reference}")
        raw_status = str(data.get("status") or "pending").lower()
        status = TransferStatus(raw_status) if raw_status in TransferStatus._value2member_map_ else TransferStatus.PENDING
        return NormalizedTransferStatus(
            provider=self.provider_name,
            provider_reference=provider_reference,
            status=status,
            amount_kobo=data.get("amount"),
            failure_reason=data.get("failure_reason"),
        )

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        if not self._webhook_secret:
            return False
        lowered = {k.lower(): v for k, v in headers.items()}
        signature = lowered.get("x-hepaid-signature") or lowered.get("x-signature") or ""
        if not signature:
            return False
        expected = hmac.new(self._webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)

    def parse_webhook(self, *, payload: dict[str, Any]) -> NormalizedPaymentEvent:
        event_name = str(payload.get("event") or payload.get("type") or "").lower()
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        mapping = {
            "payin.confirmed": PaymentEventType.PAYIN_CONFIRMED,
            "payin.success": PaymentEventType.PAYIN_CONFIRMED,
            "payin.failed": PaymentEventType.PAYIN_FAILED,
            "transfer.success": PaymentEventType.TRANSFER_SUCCESS,
            "transfer.failed": PaymentEventType.TRANSFER_FAILED,
        }
        event_type = mapping.get(event_name, PaymentEventType.UNKNOWN)
        return NormalizedPaymentEvent(
            provider=self.provider_name,
            event_id=str(payload.get("id") or data.get("reference") or ""),
            event_type=event_type,
            provider_tx_ref=data.get("reference") or data.get("tx_ref"),
            account_number=data.get("account_number"),
            amount_kobo=int(data["amount"]) if data.get("amount") is not None else None,
            failure_reason=data.get("failure_reason"),
            raw_summary={"event": event_name},
        )
