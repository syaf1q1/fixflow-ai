"""One-time registration codes for residents (FR-01), e.g. K7QM-3XPA.

The office hands the code to the owner; the resident types it into the bot with /start.
Only a keyed hash (HMAC-SHA256) is stored. bcrypt would also work, but 200 bcrypt hashes make seeding slow,
and the key (from JWT_SECRET) means a stolen database alone is not enough to guess the codes.
"""

import hashlib
import hmac
import secrets

from app.config import load_settings

# No 0/O, 1/I/L: easy to read out loud and to type on a phone.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def normalise_code(code: str) -> str:
    return code.upper().replace("-", "").replace(" ", "")


def hash_code(code: str) -> str:
    key = load_settings().jwt_secret.encode()
    return hmac.new(key, b"registration-code:" + normalise_code(code).encode(), hashlib.sha256).hexdigest()


def code_matches(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_code(code), code_hash)
