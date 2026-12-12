"""Password hashing with bcrypt (NFR-02). Plain passwords are never stored or logged."""

import bcrypt


def hash_password(password: str) -> str:
    # bcrypt only uses the first 72 bytes; the website limits passwords to 64 characters.
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())
