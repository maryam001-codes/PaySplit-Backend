from app.adapters.email.resend import ResendAdapter
from app.adapters.email.smtp import SmtpAdapter
from app.core.config import Settings
from app.ports.email import EmailProvider


def get_email_provider(settings: Settings) -> EmailProvider:
    """Return the configured EmailProvider adapter (EMAIL_PROVIDER=resend|smtp)."""
    if settings.email_provider.lower() == "smtp":
        return SmtpAdapter(settings)
    return ResendAdapter(settings)
