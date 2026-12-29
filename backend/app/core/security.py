"""Password hashing and JWT access-token helpers."""

from datetime import datetime, timedelta, timezone
import secrets
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import Settings

_password_hasher = PasswordHasher()
_dummy_password_hash = _password_hasher.hash(secrets.token_urlsafe(32))
_JWT_ALGORITHM = "HS256"


class InvalidAccessToken(ValueError):
    """The supplied bearer token is not a valid ResolveAI access token."""


def hash_password(password: str) -> str:
    """Hash a password with Argon2id using the library's safe defaults."""
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Verify a password; unknown accounts still perform an Argon2 verification."""
    stored_hash = password_hash or _dummy_password_hash
    try:
        verified = _password_hasher.verify(stored_hash, password)
    except (InvalidHashError, VerificationError):
        return False
    return verified and password_hash is not None


def create_access_token(user_id: UUID, settings: Settings) -> str:
    """Create a short-lived signed access token for a persisted user."""
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.JWT_ACCESS_TOKEN_MINUTES)
    payload = {
        "sub": str(user_id),
        "iss": settings.JWT_ISSUER,
        "iat": now,
        "exp": expires_at,
        "token_type": "access",
        "jti": secrets.token_urlsafe(16),
    }
    return jwt.encode(payload, _signing_secret(settings), algorithm=_JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> UUID:
    """Verify signature, issuer, expiration, token type, and UUID subject."""
    try:
        payload = jwt.decode(
            token,
            _signing_secret(settings),
            algorithms=[_JWT_ALGORITHM],
            issuer=settings.JWT_ISSUER,
            options={
                "require": ["exp", "iat", "iss", "sub", "token_type", "jti"],
            },
        )
        if payload.get("token_type") != "access":
            raise InvalidAccessToken("Unsupported token type.")
        subject = payload.get("sub")
        if not isinstance(subject, str):
            raise InvalidAccessToken("Invalid token subject.")
        return UUID(subject)
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise InvalidAccessToken("Invalid access token.") from exc


def _signing_secret(settings: Settings) -> str:
    if settings.JWT_SECRET_KEY is None:
        raise RuntimeError("JWT_SECRET_KEY must be configured.")
    return settings.JWT_SECRET_KEY.get_secret_value()
