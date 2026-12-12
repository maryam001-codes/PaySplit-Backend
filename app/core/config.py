from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/paysplit"
DEFAULT_JWT_SECRET_KEY = "change-me-in-env"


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

    # Email (Resend)
    resend_api_key: str = ""
    email_from: str = "PaySplit <onboarding@resend.dev>"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    settings = Settings()
    if settings.app_env.strip().lower() == "production":
        if (
            settings.database_url == DEFAULT_DATABASE_URL
            or not settings.database_url.startswith(
                ("postgres://", "postgresql://", "postgresql+psycopg://")
            )
        ):
            raise RuntimeError("DATABASE_URL must be set to a PostgreSQL connection URL in production.")
        if (
            settings.jwt_secret_key == DEFAULT_JWT_SECRET_KEY
            or len(settings.jwt_secret_key) < 32
        ):
            raise RuntimeError("JWT_SECRET_KEY must be set to a random value of at least 32 characters.")
    return settings
