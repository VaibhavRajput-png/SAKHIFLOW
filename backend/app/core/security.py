"""JWT authentication, RBAC roles, and salted PIN hashing."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import jwt

from app.core.config import get_settings
from app.core.errors import UnauthorizedError


class UserRole(StrEnum):
    """Application user roles."""

    MEMBER = "member"
    LEADER = "leader"
    ADMIN = "admin"
    FEDERATION = "federation"
    BUYER = "buyer"


def create_access_token(
    subject: str,
    role: UserRole | str,
    shg_id: str | None = None,
    member_id: str | None = None,
    expires_minutes: int | None = None,
) -> str:
    """Sign a JWT access token."""
    settings = get_settings()
    ttl = expires_minutes if expires_minutes is not None else settings.jwt_expire_minutes
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "role": str(role),
        "shg_id": shg_id,
        "member_id": member_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Verify and decode a JWT access token."""
    settings = get_settings()
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError(f"Invalid or expired token: {exc}") from exc


def hash_pin(pin: str, salt: str | None = None) -> str:
    """Hash a member PIN using PBKDF2-HMAC-SHA256 with a random 16-byte hex salt."""
    if not pin or len(pin) < 4:
        raise ValueError("PIN must be at least 4 characters")
    used_salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), used_salt.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${used_salt}${dk.hex()}"


def verify_pin(pin: str, stored_hash: str) -> bool:
    """Verify a member PIN against its stored salted hash in constant time."""
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    _, salt, expected_hex = parts
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(dk.hex(), expected_hex)
