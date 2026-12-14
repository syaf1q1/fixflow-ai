"""Password hashing with bcrypt (NFR-02). Plain passwords are never stored or logged."""

import bcrypt

MIN_LENGTH = 12
MAX_LENGTH = 64


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def password_problem(password: str) -> str | None:
    """Rules for a new password. Returns the problem in plain words, or None if it is fine."""
    if len(password) < MIN_LENGTH:
        return f"Use at least {MIN_LENGTH} characters."
    if len(password) > MAX_LENGTH:
        return f"Use at most {MAX_LENGTH} characters."
    if len(password.encode()) > 72:  # bcrypt only reads the first 72 bytes
        return "This password is too long. Use fewer special characters."
    if password.strip() != password:
        return "Do not start or end the password with a space."
    return None


# Used when the email is unknown, so a wrong email takes as long as a wrong password
# (otherwise the response time tells an attacker which emails exist).
DUMMY_HASH = hash_password("not-a-real-password-dummy")
