from functools import lru_cache
import os

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/paysplit"
DEFAULT_JWT_SECRET_KEY = "change-me-in-env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Stray spaces copied into .env or a dashboard must not break URLs or keys.
        str_strip_whitespace=True,
    )

    app_name: str = "PaySplit API"
    app_env: str = "development"
    log_level: str = "INFO"
    enable_sandbox_simulation: bool = True
    min_split_amount_kobo: int = 10_000

    # Database
    database_url: str = DEFAULT_DATABASE_URL

    # Auth / JWT
    jwt_secret_key: str = DEFAULT_JWT_SECRET_KEY
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # Paystack is the verified test-mode deployment provider; HePaid is optional.
    payment_provider: str = "paystack"
    hepaid_base_url: str = "https://hepaid-be-dev-14573850302.europe-west1.run.app/v1"
    hepaid_secret_key: str = ""
    hepaid_webhook_secret: str = ""
    paystack_base_url: str = "https://api.paystack.co"
    paystack_secret_key: str = ""

    # KYC (Dojah Nigeria sandbox)
    dojah_base_url: str = "https://sandbox.dojah.io"
    dojah_app_id: str = ""
    dojah_secret_key: str = ""
    dojah_webhook_secret: str = ""

    # Email: "resend" (HTTP API) or "smtp" (any SMTP relay, e.g. ZeptoMail)
    email_provider: str = "resend"
    resend_api_key: str = ""
    email_from: str = "PaySplit <onboarding@resend.dev>"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""

    # Pay-cycle scheduler: 0 disables the in-process loop.
    scheduler_interval_seconds: int = 0
    # Shared secret for POST /api/v1/internal/scheduler/run; empty disables it.
    scheduler_token: str = ""


def is_production(settings: "Settings") -> bool:
    """Production when APP_ENV says so, or when running on Render (RENDER=true)."""
    return settings.app_env.lower() == "production" or os.getenv("RENDER", "").strip().lower() == "true"


def validate_required_settings(settings: "Settings") -> None:
    """Fail fast with a one-line message naming the missing variable.

    Only DATABASE_URL and JWT_SECRET_KEY are required to boot. Provider keys
    stay optional: the feature that needs one returns a clear error instead.
    """
    if not is_production(settings):
        return
    if settings.database_url == DEFAULT_DATABASE_URL or not settings.database_url.startswith(
        ("postgres://", "postgresql://", "postgresql+psycopg://")
    ):
        raise RuntimeError(
            "DATABASE_URL is missing or invalid: set it to the PostgreSQL URL "
            "(on Render, the database's Internal Database URL)."
        )
    if settings.jwt_secret_key == DEFAULT_JWT_SECRET_KEY or len(settings.jwt_secret_key) < 32:
        raise RuntimeError("JWT_SECRET_KEY is missing or too short: set a random value of at least 32 characters.")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    settings = Settings()
    validate_required_settings(settings)
    return settings
