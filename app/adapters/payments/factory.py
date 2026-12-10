from app.adapters.payments.hepaid import HePaidAdapter
from app.adapters.payments.paystack import PaystackAdapter
from app.core.config import Settings
from app.ports.payment import PaymentProvider, PaymentProviderError


def get_payment_provider(settings: Settings) -> PaymentProvider:
    """Return the configured PaymentProvider adapter."""
    name = settings.payment_provider.strip().lower()
    if name == "hepaid":
        return HePaidAdapter(settings)
    if name == "paystack":
        return PaystackAdapter(settings)
    raise PaymentProviderError(f"Unsupported payment provider: {settings.payment_provider}", retryable=False)
