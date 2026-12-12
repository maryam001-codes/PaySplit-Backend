import hashlib
import hmac
import re
import time
from typing import Any
from urllib.parse import quote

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
    """PaymentProvider adapter for the documented HePaid API."""

    provider_name = "hepaid"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._base_url = settings.hepaid_base_url.rstrip("/")
        self._secret_key = settings.hepaid_secret_key
        self._webhook_secret = settings.hepaid_webhook_secret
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
        params: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        method = method.upper()
        if method in {"POST", "PUT", "PATCH", "DELETE"} and not idempotency_key:
            raise PaymentProviderError("HePaid write requests require an idempotency key.", retryable=False)

        headers = self._headers(idempotency_key)
        try:
            if self._client is not None:
                response = await self._client.request(
                    method,
                    f"{self._base_url}{path}",
                    headers=headers,
                    json=json_body,
                    params=params,
                )
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.request(
                        method,
                        f"{self._base_url}{path}",
                        headers=headers,
                        json=json_body,
                        params=params,
                    )
        except httpx.HTTPError as exc:
            raise PaymentProviderError("HePaid network request failed.", retryable=True) from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise PaymentProviderError(
                f"HePaid returned an invalid response (HTTP {response.status_code}).",
                status_code=response.status_code,
                retryable=response.status_code >= 500 or response.status_code == 429,
            ) from exc

        error_code = None
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            candidate = body["error"].get("code")
            error_code = candidate if isinstance(candidate, str) and candidate else None
        if response.status_code >= 400 or not isinstance(body, dict) or body.get("success") is not True:
            suffix = f" ({error_code})" if error_code else ""
            raise PaymentProviderError(
                f"HePaid request failed with HTTP {response.status_code}{suffix}.",
                status_code=response.status_code,
                retryable=response.status_code >= 500 or response.status_code == 429,
            )

        data = body.get("data")
        if not isinstance(data, dict):
            raise PaymentProviderError("HePaid returned an invalid data object.", retryable=False)
        return data

    @staticmethod
    def _required_text(data: dict[str, Any], key: str) -> str:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise PaymentProviderError(f"HePaid response is missing {key}.", retryable=False)
        return value

    @staticmethod
    def _normalize_transfer_status(value: Any) -> TransferStatus:
        statuses = {
            "Pending": TransferStatus.PENDING,
            "Processing": TransferStatus.PENDING,
            "Succeeded": TransferStatus.SUCCESS,
            "Failed": TransferStatus.FAILED,
        }
        if value == "Reversed":
            raise PaymentProviderError(
                "HePaid reported a reversed transfer; ledger-aware reversal handling is not implemented.",
                retryable=False,
            )
        if not isinstance(value, str) or value not in statuses:
            raise PaymentProviderError("HePaid returned an unsupported transfer status.", retryable=False)
        return statuses[value]

    # HePaid's Nigerian gateway (Monnify) needs a BVN or NIN to reserve an account.
    requires_identity = True

    async def create_virtual_account(
        self,
        *,
        user_id: str,
        full_name: str,
        email: str,
        identity_type: str | None = None,
        identity_number: str | None = None,
    ) -> VirtualAccountResult:
        if not identity_type or not identity_number:
            raise PaymentProviderError("HePaid needs the customer's BVN or NIN to reserve an account.", retryable=False)
        reference = f"paysplit_{user_id}"
        data = await self._request(
            "POST",
            "/virtual-accounts",
            json_body={
                "reference": reference,
                "customer": {"email": email, "name": full_name, "externalId": user_id},
                "accountName": f"PaySplit - {full_name}"[:100],
                "currency": "NGN",
                # Passed through to the gateway; HePaid keeps only the type.
                "identity": {"type": identity_type.strip().title(), "number": identity_number},
            },
            # Same key on retry returns HePaid's stored response, never a second account.
            idempotency_key=f"va-{user_id}",
        )
        accounts = data.get("accounts")
        account = next(
            (a for a in accounts if isinstance(a, dict) and isinstance(a.get("accountNumber"), str)),
            None,
        ) if isinstance(accounts, list) else None
        if account is None:
            raise PaymentProviderError("HePaid returned no account number to pay into.", retryable=False)
        return VirtualAccountResult(
            provider=self.provider_name,
            provider_account_ref=self._required_text(data, "id"),
            account_number=account["accountNumber"],
            account_name=str(account.get("accountName") or data.get("accountName") or full_name),
            bank_name=str(account.get("bankName") or "HePaid partner bank"),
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
            "HePaid documents no REST endpoint or dashboard flow for simulating a virtual-account deposit.",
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
            "/banks/resolve",
            params={
                "currency": "NGN",
                "bankCode": bank_code,
                "accountNumber": account_number,
            },
        )
        return BankAccountLookupResult(
            bank_code=self._required_text(data, "bankCode"),
            account_number=self._required_text(data, "accountNumber"),
            account_name=self._required_text(data, "accountName"),
        )

    async def initiate_transfer(
        self,
        *,
        amount_kobo: int,
        recipient: TransferRecipient,
        idempotency_key: str,
        narration: str,
    ) -> TransferResult:
        lookup = await self.resolve_bank_account(
            bank_code=recipient.bank_code,
            account_number=recipient.account_number,
        )
        data = await self._request(
            "POST",
            "/transfers",
            json_body={
                "reference": idempotency_key,
                "amount": amount_kobo,
                "currency": "NGN",
                "recipient": {
                    "bankCode": lookup.bank_code,
                    "accountNumber": lookup.account_number,
                    "accountName": lookup.account_name,
                },
                "narration": narration,
            },
            idempotency_key=idempotency_key,
        )
        return TransferResult(
            provider=self.provider_name,
            provider_reference=self._required_text(data, "reference"),
            idempotency_key=idempotency_key,
            amount_kobo=amount_kobo,
            currency=self._required_text(data, "currency"),
            status=self._normalize_transfer_status(data.get("status")),
            failure_reason=data.get("failureReason"),
        )

    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        reference = quote(provider_reference, safe="")
        data = await self._request("GET", f"/transfers/{reference}")
        return NormalizedTransferStatus(
            provider=self.provider_name,
            provider_reference=self._required_text(data, "reference"),
            status=self._normalize_transfer_status(data.get("status")),
            amount_kobo=data.get("amount"),
            failure_reason=data.get("failureReason"),
        )

    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        if not self._webhook_secret:
            return False
        lowered = {key.lower(): value for key, value in headers.items()}
        header = lowered.get("hepaid-signature", "")
        parts: dict[str, str] = {}
        for component in header.split(","):
            key, separator, value = component.strip().partition("=")
            if not separator or not key or key in parts:
                return False
            parts[key] = value

        timestamp = parts.get("t", "")
        signature = parts.get("v1", "")
        if not timestamp.isdigit() or not re.fullmatch(r"[0-9a-f]{64}", signature):
            return False
        if abs(time.time() - int(timestamp)) > 300:
            return False

        signed_payload = timestamp.encode("ascii") + b"." + raw_body
        expected = hmac.new(
            self._webhook_secret.encode("utf-8"),
            signed_payload,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(signature, expected)

    @staticmethod
    def _amount(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
        return None

    def parse_webhook(self, *, payload: dict[str, Any]) -> NormalizedPaymentEvent:
        event_name = str(payload.get("type") or "").lower()
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        event_id = str(payload.get("id") or "")
        provider_tx_ref = None
        account_number = None
        amount_kobo = None
        currency = "NGN"
        failure_reason = None
        event_type = PaymentEventType.UNKNOWN

        if event_name == "virtual_account.credited":
            transaction = data.get("transaction")
            virtual_account = data.get("virtualAccount")
            transaction = transaction if isinstance(transaction, dict) else {}
            virtual_account = virtual_account if isinstance(virtual_account, dict) else {}
            accounts = virtual_account.get("accounts")
            if isinstance(accounts, list):
                account = next(
                    (
                        item
                        for item in accounts
                        if isinstance(item, dict)
                        and isinstance(item.get("accountNumber"), str)
                    ),
                    None,
                )
                if account is not None:
                    account_number = account["accountNumber"]
            event_type = PaymentEventType.PAYIN_CONFIRMED
            provider_tx_ref = transaction.get("reference")
            amount_kobo = self._amount(transaction.get("amountPaid"))
            currency = str(transaction.get("currency") or "NGN")
            failure_reason = transaction.get("failureReason")
        elif event_name in {"transfer.succeeded", "transfer.failed"}:
            event_type = (
                PaymentEventType.TRANSFER_SUCCESS
                if event_name == "transfer.succeeded"
                else PaymentEventType.TRANSFER_FAILED
            )
            provider_tx_ref = data.get("reference")
            amount_kobo = self._amount(data.get("amount"))
            currency = str(data.get("currency") or "NGN")
            failure_reason = data.get("failureReason")
        elif event_name == "transfer.reversed":
            raise PaymentProviderError(
                "HePaid transfer reversals require ledger reconciliation, which is not implemented.",
                retryable=False,
            )

        return NormalizedPaymentEvent(
            provider=self.provider_name,
            event_id=event_id,
            event_type=event_type,
            provider_tx_ref=provider_tx_ref,
            account_number=account_number,
            amount_kobo=amount_kobo,
            currency=currency,
            failure_reason=failure_reason if isinstance(failure_reason, str) else None,
            raw_summary={"event": event_name},
        )
