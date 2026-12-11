from app.adapters.verification.dojah import DojahAdapter
from app.core.config import Settings
from app.ports.verification import UnsupportedRegionError, VerificationProvider


class RegionKycRouter:
    """Selects the regional VerificationProvider adapter based on user country."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def for_country(self, country: str) -> VerificationProvider:
        code = country.strip().upper()
        if code == "NG":
            return DojahAdapter(self._settings)
        raise UnsupportedRegionError(f"KYC verification is not yet supported for country '{code}'.")
