from datetime import UTC, datetime, timedelta

import jwt

from app.config import load_settings
from app.security.tokens import create_session_token, hash_link_token, new_link_token, read_session_token


def test_session_token_round_trip():
    assert read_session_token(create_session_token(7, "staff")) == 7


def test_changed_or_foreign_tokens_are_refused():
    token = create_session_token(7, "staff")
    assert read_session_token(token[:-2] + "xx") is None
    forged = jwt.encode({"sub": "1", "role": "admin"}, "a-different-secret-key-of-32-bytes!", algorithm="HS256")
    assert read_session_token(forged) is None
    assert read_session_token("") is None


def test_expired_token_is_refused():
    old = datetime.now(UTC) - timedelta(hours=load_settings().session_hours + 1)
    assert read_session_token(create_session_token(7, "staff", now=old)) is None


def test_link_tokens_are_random_and_only_the_hash_is_kept():
    a, b = new_link_token(), new_link_token()
    assert a != b and len(a) >= 40
    assert len(hash_link_token(a)) == 64 and a not in hash_link_token(a)
