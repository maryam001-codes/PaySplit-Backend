from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Any
import uuid

import jwt

from app.core.config import Settings


class SecurityError(Exception):
    """Raised when token decoding or verification fails."""


def hash_password(password: str) -> str:
    """Hash a password using scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash."""
    try:
        scheme, salt_hex, dk_hex = stored_hash.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    salt = bytes.fromhex(salt_hex)
    expected = bytes.fromhex(dk_hex)
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(actual, expected)


def generate_token(nbytes: int = 32) -> str:
    """Generate a URL-safe random token."""
    return secrets.token_urlsafe(nbytes)


def hash_token(raw_token: str) -> str:
    """Hash an opaque token with SHA-256 before storing in the database."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def mask_identifier(value: str, visible_tail: int = 4) -> str:
    """Mask sensitive identifiers (BVN, NIN, bank account numbers) leaving only tail digits."""
    if len(value) <= visible_tail:
        return "*" * len(value)
    return ("*" * (len(value) - visible_tail)) + value[-visible_tail:]


def create_access_token(*, user_id: uuid.UUID, settings: Settings) -> str:
    """Issue a signed HS256 JWT access token."""
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings) -> uuid.UUID:
    """Decode and validate an access JWT, returning the user UUID."""
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError as exc:
        raise SecurityError("Invalid or expired access token.") from exc
    if payload.get("type") != "access" or not payload.get("sub"):
        raise SecurityError("Invalid token type or subject.")
    try:
        return uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise SecurityError("Invalid subject UUID.") from exc
