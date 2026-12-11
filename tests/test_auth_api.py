import re

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.dependencies import get_email_client
from app.core.rate_limit import rate_limiter
from app.db.base import Base
from app.db.session import get_db
import app.models  # noqa: F401
from app.models.transfer import AuditLog
from app.ports.email import EmailProvider, EmailResult
from app.main import create_app


class FakeEmailProvider(EmailProvider):
    provider_name = "fake"

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_email(
        self,
        *,
        to: str,
        subject: str,
        html_body: str,
        text_body: str | None = None,
        idempotency_key: str | None = None,
    ) -> EmailResult:
        self.sent.append({"to": to, "subject": subject, "html_body": html_body})
        return EmailResult(provider="fake", message_id=f"msg_{len(self.sent)}")


@pytest.fixture
def auth_client() -> tuple[TestClient, FakeEmailProvider, sessionmaker[Session]]:
    rate_limiter.reset()
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    fake_email = FakeEmailProvider()

    app = create_app()

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_email_client] = lambda: fake_email

    with TestClient(app) as client:
        yield client, fake_email, session_factory


def _extract_code(html_body: str) -> str:
    match = re.search(r"<code>([^<]+)</code>", html_body)
    assert match is not None
    return match.group(1)


def test_register_verify_login_refresh_and_reset_flow(
    auth_client: tuple[TestClient, FakeEmailProvider, sessionmaker[Session]],
) -> None:
    client, fake_email, session_factory = auth_client

    # 1. Register
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Ada",
            "last_name": "Lovelace",
            "email": "Ada@Example.com",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["user"]["email"] == "ada@example.com"
    assert resp.json()["user"]["email_verified"] is False
    assert len(fake_email.sent) == 1
    verify_token = _extract_code(fake_email.sent[0]["html_body"])

    # Duplicate registration -> 409
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "first_name": "Ada",
            "last_name": "Lovelace",
            "email": "ada@example.com",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
    )
    assert dup.status_code == 409

    # 2. Verify email
    v_resp = client.post("/api/v1/auth/verify-email", json={"token": verify_token})
    assert v_resp.status_code == 200

    # Reusing verification token fails
    v_reuse = client.post("/api/v1/auth/verify-email", json={"token": verify_token})
    assert v_reuse.status_code == 400

    # 3. Login & /me
    login_resp = client.post("/api/v1/auth/login", json={"email": "ada@example.com", "password": "Password123!"})
    assert login_resp.status_code == 200
    tokens = login_resp.json()
    assert tokens["user"]["email_verified"] is True

    me_resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "ada@example.com"

    # 4. Refresh rotation
    ref_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert ref_resp.status_code == 200
    new_tokens = ref_resp.json()
    assert new_tokens["refresh_token"] != tokens["refresh_token"]

    # Old refresh token cannot be reused
    old_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert old_ref.status_code == 401

    # 5. Forgot + reset password
    fp_resp = client.post("/api/v1/auth/forgot-password", json={"email": "ada@example.com"})
    assert fp_resp.status_code == 200
    reset_token = _extract_code(fake_email.sent[-1]["html_body"])

    rp_resp = client.post(
        "/api/v1/auth/reset-password",
        json={
            "token": reset_token,
            "new_password": "NewPassword456!",
            "confirm_password": "NewPassword456!",
        },
    )
    assert rp_resp.status_code == 200

    # Existing refresh token revoked on password reset
    revoked = client.post("/api/v1/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]})
    assert revoked.status_code == 401

    # Login works with new password
    new_login = client.post("/api/v1/auth/login", json={"email": "ada@example.com", "password": "NewPassword456!"})
    assert new_login.status_code == 200

    with session_factory() as db:
        actions = [row.action for row in db.scalars(select(AuditLog)).all()]
        assert "auth.register" in actions
        assert "auth.verify_email" in actions
        assert "auth.reset_password" in actions


def test_login_rate_limiting(
    auth_client: tuple[TestClient, FakeEmailProvider, sessionmaker[Session]],
) -> None:
    client, _, _ = auth_client
    for _ in range(10):
        resp = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
        assert resp.status_code == 401
    limited = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    assert limited.status_code == 429
