from abc import ABC, abstractmethod
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class TransferStatus(str, Enum):
    """Normalized internal transfer statuses."""

    PENDING = "pending"
    RETRYING = "retrying"
    SUCCESS = "success"
    FAILED = "failed"


class PaymentEventType(str, Enum):
    """Normalized payment webhook event types."""

    PAYIN_CONFIRMED = "payin.confirmed"
    PAYIN_FAILED = "payin.failed"
    TRANSFER_SUCCESS = "transfer.success"
    TRANSFER_FAILED = "transfer.failed"
    UNKNOWN = "unknown"


class PaymentProviderError(Exception):
    """Raised when a payment provider call fails or returns an invalid response."""

    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class VirtualAccountResult(BaseModel):
    """Normalized dedicated virtual collection account response."""

    provider: str
    provider_account_ref: str
    account_number: str
    account_name: str
    bank_name: str
    currency: str = "NGN"


class PayInSimulationResult(BaseModel):
    """Normalized result of a sandbox pay-in simulation."""

    provider: str
    provider_tx_ref: str
    account_number: str
    amount_kobo: int = Field(gt=0)
    currency: str = "NGN"
    status: str


class BankAccountLookupResult(BaseModel):
    """Normalized bank account name-lookup result."""

    bank_code: str
    account_number: str
    account_name: str


class TransferRecipient(BaseModel):
    """Normalized external beneficiary payout target."""

    name: str
    bank_code: str
    account_number: str


class TransferResult(BaseModel):
    """Normalized outbound transfer initiation result."""

    provider: str
    provider_reference: str
    idempotency_key: str
    amount_kobo: int = Field(gt=0)
    currency: str = "NGN"
    status: TransferStatus
    failure_reason: str | None = None


class NormalizedTransferStatus(BaseModel):
    """Normalized transfer status query result."""

    provider: str
    provider_reference: str
    status: TransferStatus
    amount_kobo: int | None = None
    failure_reason: str | None = None


class NormalizedPaymentEvent(BaseModel):
    """Normalized inbound payment or transfer webhook event."""

    provider: str
    event_id: str
    event_type: PaymentEventType
    provider_tx_ref: str | None = None
    account_number: str | None = None
    amount_kobo: int | None = None
    currency: str = "NGN"
    failure_reason: str | None = None
    raw_summary: dict[str, Any] = Field(default_factory=dict)


class PaymentProvider(ABC):
    """Provider-agnostic payment rail interface."""

    provider_name: str

    @abstractmethod
    async def create_virtual_account(
        self,
        *,
        user_id: str,
        full_name: str,
        email: str,
        identity_type: str | None = None,
        identity_number: str | None = None,
    ) -> VirtualAccountResult:
        """Provision a dedicated virtual collection account for a verified user."""

    @abstractmethod
    async def simulate_pay_in(
        self,
        *,
        account_number: str,
        amount_kobo: int,
        reference: str,
    ) -> PayInSimulationResult:
        """Simulate an incoming salary pay-in in sandbox mode."""

    @abstractmethod
    async def resolve_bank_account(
        self,
        *,
        bank_code: str,
        account_number: str,
    ) -> BankAccountLookupResult:
        """Verify and return the account name for a Nigerian bank account."""

    @abstractmethod
    async def initiate_transfer(
        self,
        *,
        amount_kobo: int,
        recipient: TransferRecipient,
        idempotency_key: str,
        narration: str,
    ) -> TransferResult:
        """Initiate an idempotent outbound transfer to a beneficiary."""

    @abstractmethod
    async def get_transfer_status(self, *, provider_reference: str) -> NormalizedTransferStatus:
        """Reconcile the authoritative status of a transfer with the provider."""

    @abstractmethod
    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        """Verify the cryptographic signature of an incoming provider webhook."""

    @abstractmethod
    def parse_webhook(self, *, payload: dict[str, Any]) -> NormalizedPaymentEvent:
        """Map a verified provider webhook payload into a NormalizedPaymentEvent."""
