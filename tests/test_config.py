import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_production_settings_require_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 48)

    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        get_settings()


def test_production_settings_require_strong_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:password@localhost/paysplit")
    monkeypatch.setenv("JWT_SECRET_KEY", "")

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        get_settings()


def test_optional_provider_secrets_do_not_block_production_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:password@localhost/paysplit")
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 48)
    monkeypatch.setenv("HEPAID_WEBHOOK_SECRET", "")
    monkeypatch.setenv("DOJAH_WEBHOOK_SECRET", "")

    settings = get_settings()

    assert settings.hepaid_webhook_secret == ""
    assert settings.dojah_webhook_secret == ""
