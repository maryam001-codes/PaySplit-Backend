from abc import ABC, abstractmethod

from pydantic import BaseModel


class EmailProviderError(Exception):
    """Raised when transactional email delivery fails."""

    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class EmailResult(BaseModel):
    """Normalized transactional email dispatch result."""

    provider: str
    message_id: str


class EmailProvider(ABC):
    """Provider-agnostic transactional email interface."""

    provider_name: str

    @abstractmethod
    async def send_email(
        self,
        *,
        to: str,
        subject: str,
        html_body: str,
        text_body: str | None = None,
        idempotency_key: str | None = None,
    ) -> EmailResult:
        """Send a transactional email."""
