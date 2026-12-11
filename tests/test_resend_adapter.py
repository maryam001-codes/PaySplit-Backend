import httpx
import pytest

from app.adapters.email.resend import ResendAdapter
from app.core.config import Settings
from app.ports.email import EmailProviderError


def _settings() -> Settings:
    return Settings(resend_api_key="re_test_placeholder", email_from="PaySplit <onboarding@resend.dev>")


@pytest.mark.anyio
async def test_resend_adapter_sends_email() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/emails"
        assert request.headers["Authorization"] == "Bearer re_test_placeholder"
        assert request.headers["Idempotency-Key"] == "email-1"
        return httpx.Response(200, json={"id": "msg_123"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = ResendAdapter(_settings(), client=client)
        result = await adapter.send_email(
            to="delivered@resend.dev",
            subject="Verify your email",
            html_body="<p>Code: 123456</p>",
            idempotency_key="email-1",
        )
        assert result.provider == "resend"
        assert result.message_id == "msg_123"


@pytest.mark.anyio
async def test_resend_missing_key_raises() -> None:
    adapter = ResendAdapter(Settings(resend_api_key=""))
    with pytest.raises(EmailProviderError):
        await adapter.send_email(to="a@b.com", subject="Hi", html_body="<p>Hi</p>")
