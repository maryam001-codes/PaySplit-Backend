import uuid

from fastapi import HTTPException
import pytest

from app.core.config import Settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import (
    SecurityError,
    create_access_token,
    decode_access_token,
    hash_password,
    hash_token,
    mask_identifier,
    verify_password,
)


def test_password_hash_and_verify() -> None:
    hashed = hash_password("StrongPass123!")
    assert hashed.startswith("scrypt$")
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("WrongPass", hashed) is False


def test_jwt_roundtrip_and_invalid_token() -> None:
    settings = Settings(jwt_secret_key="test-secret-key-for-unit-tests")
    uid = uuid.uuid4()
    token = create_access_token(user_id=uid, settings=settings)
    assert decode_access_token(token, settings) == uid

    with pytest.raises(SecurityError):
        decode_access_token("not.a.jwt", settings)


def test_hash_token_and_mask_identifier() -> None:
    assert hash_token("abc") != "abc"
    assert len(hash_token("abc")) == 64
    assert mask_identifier("22222222222") == "*******2222"


def test_sliding_window_rate_limiter() -> None:
    limiter = SlidingWindowRateLimiter()
    limiter.check("login:1.2.3.4", limit=2, window_seconds=60)
    limiter.check("login:1.2.3.4", limit=2, window_seconds=60)
    with pytest.raises(HTTPException) as exc:
        limiter.check("login:1.2.3.4", limit=2, window_seconds=60)
    assert exc.value.status_code == 429


def test_rate_limit_uses_proxy_appended_ip_not_spoofable_first_entry() -> None:
    from starlette.requests import Request

    from app.core.rate_limit import client_ip_from_request

    def req(xff: str | None) -> Request:
        headers = [(b"x-forwarded-for", xff.encode())] if xff else []
        return Request({"type": "http", "headers": headers, "client": ("10.0.0.9", 1234)})

    # Attacker sends a fake first entry; Render appends the real address last.
    assert client_ip_from_request(req("1.2.3.4, 203.0.113.7")) == "203.0.113.7"
    assert client_ip_from_request(req("203.0.113.7")) == "203.0.113.7"
    assert client_ip_from_request(req(None)) == "10.0.0.9"
