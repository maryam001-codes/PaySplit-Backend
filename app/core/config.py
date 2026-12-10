from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "PaySplit API"
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    enable_sandbox_simulation: bool = True
    min_split_amount_kobo: int = 10_000

    # Database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/paysplit"

    # Auth / JWT
    jwt_secret_key: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # Payments (HePaid primary, Paystack fallback)
    payment_provider: str = "hepaid"
    hepaid_base_url: str = "https://hepaid-docs.tobee.dev"
    hepaid_secret_key: str = ""
    hepaid_webhook_secret: str = ""
    paystack_base_url: str = "https://api.paystack.co"
    paystack_secret_key: str = ""

    # KYC (Dojah Nigeria sandbox)
    dojah_base_url: str = "https://sandbox.dojah.io"
    dojah_app_id: str = ""
    dojah_secret_key: str = ""
    dojah_webhook_secret: str = ""

    # Email (Resend)
    resend_api_key: str = ""
    email_from: str = "PaySplit <onboarding@resend.dev>"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
