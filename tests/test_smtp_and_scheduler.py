import asyncio
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import sessionmaker

from app.adapters.email.factory import get_email_provider
from app.adapters.email.resend import ResendAdapter
from app.adapters.email.smtp import SmtpAdapter
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.ports.email import EmailProviderError
from tests.db_utils import make_test_engine


def _smtp_settings(**overrides) -> Settings:
    values = dict(
        email_provider="smtp",
        smtp_host="smtp.example.test",
        smtp_port=587,
        smtp_username="user",
        smtp_password="pw",
        smtp_from="PaySplit <noreply@example.test>",
    )
    values.update(overrides)
    return Settings(**values)


def test_factory_selects_provider() -> None:
    assert isinstance(get_email_provider(_smtp_settings()), SmtpAdapter)
    assert isinstance(get_email_provider(Settings(email_provider="resend")), ResendAdapter)


def test_smtp_starttls_send_on_587() -> None:
    server = MagicMock()
    with patch("app.adapters.email.smtp.smtplib.SMTP", return_value=server) as smtp_cls:
        result = asyncio.run(
            SmtpAdapter(_smtp_settings()).send_email(to="a@example.test", subject="Hi", html_body="<p>x</p>")
        )
    smtp_cls.assert_called_once()
    entered = server
    entered.starttls.assert_called_once()
    entered.login.assert_called_once_with("user", "pw")
    sent = entered.send_message.call_args.args[0]
    assert sent["To"] == "a@example.test" and sent["Subject"] == "Hi"
    assert result.provider == "smtp" and result.message_id


def test_smtp_implicit_tls_on_465() -> None:
    server = MagicMock()
    with patch("app.adapters.email.smtp.smtplib.SMTP_SSL", return_value=server) as ssl_cls:
        asyncio.run(SmtpAdapter(_smtp_settings(smtp_port=465)).send_email(to="a@x.test", subject="s", html_body="b"))
    ssl_cls.assert_called_once()
    server.starttls.assert_not_called()
    server.send_message.assert_called_once()


def test_smtp_missing_config_and_failure_are_clear() -> None:
    with pytest.raises(EmailProviderError, match="SMTP_HOST"):
        asyncio.run(SmtpAdapter(_smtp_settings(smtp_host="")).send_email(to="a@x.test", subject="s", html_body="b"))
    with patch("app.adapters.email.smtp.smtplib.SMTP", side_effect=OSError("secret-ish reply")):
        with pytest.raises(EmailProviderError) as info:
            asyncio.run(SmtpAdapter(_smtp_settings()).send_email(to="a@x.test", subject="s", html_body="b"))
    assert "secret-ish" not in str(info.value)


@pytest.fixture
def internal_client():
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    state = {"settings": Settings(scheduler_token="", payment_provider="paystack")}
    app = create_app()

    def override_db():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: state["settings"]
    with TestClient(app) as client:
        yield client, state


def test_scheduler_trigger_is_hidden_without_token(internal_client) -> None:
    client, _ = internal_client
    assert client.post("/api/v1/internal/scheduler/run").status_code == 404


def test_scheduler_trigger_requires_matching_token_and_runs(internal_client) -> None:
    client, state = internal_client
    state["settings"] = Settings(scheduler_token="t" * 40, payment_provider="paystack")
    assert client.post("/api/v1/internal/scheduler/run", headers={"X-Scheduler-Token": "wrong"}).status_code == 401
    ok = client.post("/api/v1/internal/scheduler/run", headers={"X-Scheduler-Token": "t" * 40})
    assert ok.status_code == 200
    assert ok.json() == {"status": "completed", "credits_processed": 0, "transfers_reconciled": 0, "errors": 0}
