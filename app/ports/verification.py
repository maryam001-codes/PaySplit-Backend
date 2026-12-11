from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import KycIdType, KycStatus


class VerificationProviderError(Exception):
    """Raised when a KYC provider call fails or returns an invalid response."""

    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class UnsupportedRegionError(VerificationProviderError):
    """Raised when no KYC adapter is configured for the user's country."""


class KycSessionResult(BaseModel):
    """Normalized response from starting a regional KYC verification."""

    provider: str
    provider_reference: str
    status: KycStatus
    liveness_status: str | None = None
    next_step: str | None = None
    raw_summary: dict[str, Any] = Field(default_factory=dict)


class NormalizedKycResult(BaseModel):
    """Normalized KYC status query result."""

    provider: str
    provider_reference: str
    status: KycStatus
    liveness_status: str | None = None
    rejection_reason: str | None = None


class NormalizedKycEvent(BaseModel):
    """Normalized inbound KYC webhook event."""

    provider: str
    event_id: str
    provider_reference: str
    status: KycStatus
    liveness_status: str | None = None
    rejection_reason: str | None = None
    raw_summary: dict[str, Any] = Field(default_factory=dict)


class VerificationProvider(ABC):
    """Provider-agnostic regional identity verification interface."""

    provider_name: str

    @abstractmethod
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
        """Initiate identity verification with the regional provider."""

    @abstractmethod
    async def get_status(self, *, provider_reference: str) -> NormalizedKycResult:
        """Fetch authoritative verification status from the provider."""

    @abstractmethod
    def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> bool:
        """Verify cryptographic webhook signature."""

    @abstractmethod
    def parse_webhook(self, *, payload: dict[str, Any]) -> NormalizedKycEvent:
        """Map a verified provider webhook payload into a NormalizedKycEvent."""
