"""EmailProvider adapter for any SMTP relay (for example ZeptoMail).

Uses only the standard library. Port 465 uses implicit TLS; any other port
uses STARTTLS. The blocking SMTP call runs in a worker thread so it never
blocks the event loop.
"""

import asyncio
from email.message import EmailMessage
from email.utils import make_msgid
import smtplib
import ssl

from app.core.config import Settings
from app.ports.email import EmailProvider, EmailProviderError, EmailResult


class SmtpAdapter(EmailProvider):
    provider_name = "smtp"

    def __init__(self, settings: Settings, timeout: float = 20.0) -> None:
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._username = settings.smtp_username
        self._password = settings.smtp_password
        self._from = settings.smtp_from or settings.email_from
        self._timeout = timeout

    def _build(self, *, to: str, subject: str, html_body: str, text_body: str | None) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = self._from
        msg["To"] = to
        msg["Subject"] = subject
        domain = self._from.rsplit("@", 1)[-1].strip(" >") or "paysplit.local"
        msg["Message-ID"] = make_msgid(domain=domain)
        msg.set_content(text_body or "This email requires an HTML-capable client.")
        msg.add_alternative(html_body, subtype="html")
        return msg

    def _send_blocking(self, msg: EmailMessage) -> None:
        context = ssl.create_default_context()
        if self._port == 465:
            server: smtplib.SMTP = smtplib.SMTP_SSL(self._host, self._port, timeout=self._timeout, context=context)
        else:
            server = smtplib.SMTP(self._host, self._port, timeout=self._timeout)
        with server:
            if self._port != 465:
                server.starttls(context=context)
            if self._username:
                server.login(self._username, self._password)
            server.send_message(msg)

    async def send_email(
        self,
        *,
        to: str,
        subject: str,
        html_body: str,
        text_body: str | None = None,
        idempotency_key: str | None = None,
    ) -> EmailResult:
        if not self._host or not self._from:
            raise EmailProviderError("SMTP_HOST and SMTP_FROM must be configured.", retryable=False)
        msg = self._build(to=to, subject=subject, html_body=html_body, text_body=text_body)
        try:
            await asyncio.to_thread(self._send_blocking, msg)
        except smtplib.SMTPAuthenticationError as exc:
            raise EmailProviderError("SMTP authentication failed.", retryable=False) from exc
        except (smtplib.SMTPException, OSError) as exc:
            # Never include server replies: they can echo addresses or credentials.
            raise EmailProviderError(f"SMTP delivery failed ({type(exc).__name__}).", retryable=True) from exc
        return EmailResult(provider=self.provider_name, message_id=str(msg["Message-ID"]))
