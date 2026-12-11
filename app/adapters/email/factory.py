from app.adapters.email.resend import ResendAdapter
from app.core.config import Settings
from app.ports.email import EmailProvider


def get_email_provider(settings: Settings) -> EmailProvider:
    """Return the configured EmailProvider adapter."""
    return ResendAdapter(settings)
