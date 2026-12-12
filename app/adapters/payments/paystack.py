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


class PaystackAdapter(PaymentProvider):
    """PaymentProvider adapter for Paystack Test/Live API."""

    provider_name = "paystack"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._base_url = settings.paystack_base_url.rstrip("/")
        self._secret_key = settings.paystack_secret_key
        self._client = client

    def _headers(self) -> dict[str, str]:
        if not self._secret_key:
            raise PaymentProviderError("PAYSTACK_SECRET_KEY is not configured.", retryable=False)
        return {
            "Authorization": f"Bearer {self._secret_key}",
            "Content-Type": "application/json",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = self._headers()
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
            raise PaymentProviderError(f"Paystack network error: {exc}", retryable=True) from exc

        if resp.status_code >= 400:
            raise PaymentProviderError(
                f"Paystack HTTP {resp.status_code}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        body = resp.json()
        if isinstance(body, dict) and body.get("status") is False:
            raise PaymentProviderError(str(body.get("message") or "Paystack request failed"), retryable=False)
        return body.get("data", {}) if isinstance(body, dict) else {}

    async def create_virtual_account(
        self,
        *,
        user_id: str,
        full_name: str,
        email: str,
        identity_type: str | None = None,
        identity_number: str | None = None,
    ) -> VirtualAccountResult:
        # Ensure customer exists in Paystack, then assign dedicated account with preferred_bank="test-bank" in test mode.
        parts = full_name.strip().split(maxsplit=1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else parts[0]
        customer = await self._request(
            "POST",
            "/customer",
            json_body={"email": email, "first_name": first_name, "last_name": last_name},
        )
        customer_code = customer.get("customer_code")
        if not customer_code:
            raise PaymentProviderError("Paystack did not return customer_code", retryable=False)

        preferred_bank = "test-bank" if self._secret_key.startswith("sk_test_") else "wema-bank"
        data = await self._request(
            "POST",
            "/dedicated_account",
            json_body={"customer": customer_code, "preferred_bank": preferred_bank},
        )
        bank = data.get("bank") or {}
        return VirtualAccountResult(
            provider=self.provider_name,
            provider_account_ref=str(data.get("id") or customer_code),
            account_number=str(data.get("account_number") or ""),
            account_name=str(data.get("account_name") or full_name),
            bank_name=str(bank.get("name") or preferred_bank),
            currency=str(data.get("currency") or "NGN"),
        )

    async def simulate_pay_in(
        self,
        *,
        account_number: str,
        amount_kobo: int,
        reference: str,
    ) -> PayInSimulationResult:
        raise PaymentProviderError(
            "Paystack does not expose a REST simulate-payin endpoint; simulate via Paystack Dashboard/test-bank or signed charge.success webhook.",
            retryable=False,
        )

    async def resolve_bank_account(
        self,
        *,
        bank_code: str,
        account_number: str,
    ) -> BankAccountLookupResult:
        data = await self._request(
            "GET",
            "/bank/resolve",
            params={"account_number": account_number, "bank_code": bank_code},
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
        recipient_data = await self._request(
            "POST",
            "/transferrecipient",
            json_body={
                "type": "nuban",
                "name": recipient.name,
                "account_number": recipient.account_number,
                "bank_code": recipient.bank_code,
                "currency": "NGN",
            },
        )
        recipient_code = recipient_data.get("recipient_code")
        if not recipient_code:
            raise PaymentProviderError("Paystack did not return recipient_code", retryable=False)

        data = await self._request(
            "POST",
            "/transfer",
            json_body={
                "source": "balance",
                "amount": amount_kobo,
                "recipient": recipient_code,
                "reference": idempotency_key,
                "reason": narration,
            },
        )
        raw_status = str(data.get("status") or "pending").lower()
        status = TransferStatus(raw_status) if raw_status in TransferStatus._value2member_map_ else TransferStatus.PENDING
        return TransferResult(
            provider=self.provider_name,
            provider_reference=str(data.get("reference") or idempotency_key),
            idempotency_key=idempotency_key,
            amount_kobo=amount_kobo,
            status=status,
            failure_reason=data.get("failures"),
        )

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        data = await self._request("GET", f"/transfer/verify/{provider_reference}")
        raw_status = str(data.get("status") or "pending").lower()
        status = TransferStatus(raw_status) if raw_status in TransferStatus._value2member_map_ else TransferStatus.PENDING
        return NormalizedTransferStatus(
            provider=self.provider_name,
            provider_reference=provider_reference,
            status=status,
            amount_kobo=data.get("amount"),
            failure_reason=data.get("reason"),
        )

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        if not self._secret_key:
            return False
        lowered = {k.lower(): v for k, v in headers.items()}
        signature = lowered.get("x-paystack-signature") or ""
        if not signature:
            return False
        expected = hmac.new(self._secret_key.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
        return hmac.compare_digest(signature, expected)

    def parse_webhook(self, *, payload: dict[str, Any]) -> NormalizedPaymentEvent:
        event_name = str(payload.get("event") or "").lower()
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        mapping = {
            "charge.success": PaymentEventType.PAYIN_CONFIRMED,
            "transfer.success": PaymentEventType.TRANSFER_SUCCESS,
            "transfer.failed": PaymentEventType.TRANSFER_FAILED,
            "transfer.reversed": PaymentEventType.TRANSFER_FAILED,
        }
        event_type = mapping.get(event_name, PaymentEventType.UNKNOWN)
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        authorization = data.get("authorization") if isinstance(data.get("authorization"), dict) else {}
        account_number = (
            authorization.get("receiver_bank_account_number")
            or metadata.get("receiver_account_number")
            or data.get("account_number")
        )
        return NormalizedPaymentEvent(
            provider=self.provider_name,
            event_id=str(data.get("id") or data.get("reference") or ""),
            event_type=event_type,
            provider_tx_ref=data.get("reference"),
            account_number=account_number,
            amount_kobo=int(data["amount"]) if data.get("amount") is not None else None,
            failure_reason=data.get("gateway_response") or data.get("reason"),
            raw_summary={"event": event_name},
        )
