import httpx

from app.core.config import Settings
from app.ports.email import EmailProvider, EmailProviderError, EmailResult


class ResendAdapter(EmailProvider):
    """EmailProvider adapter for Resend REST API (https://api.resend.com)."""

    provider_name = "resend"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._base_url = "https://api.resend.com"
        self._api_key = settings.resend_api_key
        self._email_from = settings.email_from
        self._client = client

    async def send_email(
        self,
        *,
        to: str,
        subject: str,
        html_body: str,
        text_body: str | None = None,
        idempotency_key: str | None = None,
    ) -> EmailResult:
        if not self._api_key:
            raise EmailProviderError("RESEND_API_KEY is not configured.", retryable=False)

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        payload: dict[str, object] = {
            "from": self._email_from,
            "to": [to],
            "subject": subject,
            "html": html_body,
        }
        if text_body:
            payload["text"] = text_body

        try:
            if self._client is not None:
                resp = await self._client.post(f"{self._base_url}/emails", headers=headers, json=payload)
            else:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(f"{self._base_url}/emails", headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise EmailProviderError(f"Resend network error: {exc}", retryable=True) from exc

        if resp.status_code >= 400:
            raise EmailProviderError(
                f"Resend HTTP {resp.status_code}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        body = resp.json()
        return EmailResult(provider=self.provider_name, message_id=str(body.get("id") or ""))
