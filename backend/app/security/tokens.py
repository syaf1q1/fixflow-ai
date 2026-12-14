"""Login session tokens (JWT in an httpOnly cookie) and one-time email links."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

import jwt

from app.config import load_settings

SESSION_COOKIE = "ff_session"
_ALGORITHM = "HS256"


def create_session_token(user_id: int, role: str, now: datetime | None = None) -> str:
    settings = load_settings()
    now = now or datetime.now(UTC)
    claims = {"sub": str(user_id), "role": role, "iat": now, "exp": now + timedelta(hours=settings.session_hours)}
    return jwt.encode(claims, settings.jwt_secret, algorithm=_ALGORITHM)


def read_session_token(token: str) -> int | None:
    """Returns the user id, or None if the token is missing, changed, signed with another key or expired."""
    try:
        claims = jwt.decode(token, load_settings().jwt_secret, algorithms=[_ALGORITHM])
        return int(claims["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def new_link_token() -> str:
    """Random token for a one-time email link (256 bits)."""
    return secrets.token_urlsafe(32)


def hash_link_token(token: str) -> str:
    """Only this hash is stored, so a copy of the database cannot be used to verify accounts."""
    return hashlib.sha256(token.encode()).hexdigest()
