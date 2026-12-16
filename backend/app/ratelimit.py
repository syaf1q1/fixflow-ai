"""Limits kept in Redis (NFR-08): per Telegram user, and per website account for forgot password.

- Messages: at most MESSAGES_PER_MINUTE per minute. The first message over the limit gets one warning;
  the rest are ignored until the minute is over, so a flood cannot make the bot spam back or fill the database.
- Forgot password (website): at most RESET_REQUESTS_PER_HOUR emails per account address per hour, so nobody can
  flood a mailbox with reset emails.
- Registration codes: after MAX_WRONG_CODES wrong tries the user is blocked for an hour, so nobody can
  guess codes by trying many (a code has about 850 billion possibilities, but there is no reason to allow guessing).

If Redis is down, the limits are skipped (the bot keeps working) and a warning is printed. This trade-off is
written down in docs/ARCHITECTURE.md.
"""

import hashlib
import time
from functools import lru_cache
from typing import Literal

import redis

from app.config import load_settings

MAX_WRONG_CODES = 5
RESET_REQUESTS_PER_HOUR = 3
CODE_BLOCK_SECONDS = 3600

Decision = Literal["ok", "warn", "ignore"]


@lru_cache
def _client() -> redis.Redis:
    return redis.Redis.from_url(load_settings().redis_url, socket_timeout=2, socket_connect_timeout=2)


def _message_key(telegram_user_id: int) -> str:
    return f"ff:msg:{telegram_user_id}:{int(time.time() // 60)}"  # one counter per user per clock minute


def _code_key(telegram_user_id: int) -> str:
    return f"ff:badcode:{telegram_user_id}"


def check_message(telegram_user_id: int) -> Decision:
    """Count this message. "ok" = handle it, "warn" = send the too-many message once, "ignore" = do nothing."""
    try:
        key = _message_key(telegram_user_id)
        count = _client().incr(key)
        if count == 1:
            _client().expire(key, 120)  # removed automatically shortly after its minute
    except redis.RedisError:
        print("Warning: Redis not reachable, message limit skipped.")
        return "ok"
    limit = load_settings().messages_per_minute
    if count <= limit:
        return "ok"
    return "warn" if count == limit + 1 else "ignore"


def codes_blocked(telegram_user_id: int) -> bool:
    try:
        tries = _client().get(_code_key(telegram_user_id))
    except redis.RedisError:
        print("Warning: Redis not reachable, registration limit skipped.")
        return False
    return tries is not None and int(tries) >= MAX_WRONG_CODES


def record_wrong_code(telegram_user_id: int) -> None:
    try:
        key = _code_key(telegram_user_id)
        _client().incr(key)
        _client().expire(key, CODE_BLOCK_SECONDS)  # the hour starts again from the latest wrong try
    except redis.RedisError:
        print("Warning: Redis not reachable, wrong code not counted.")


def reset(telegram_user_id: int) -> None:
    """Clear both limits for one user (used by the tests, and by staff if a resident is blocked by mistake)."""
    client = _client()
    for key in client.scan_iter(f"ff:msg:{telegram_user_id}:*"):
        client.delete(key)
    client.delete(_code_key(telegram_user_id))


def reset_request_allowed(email: str) -> bool:
    """Counts one forgot-password request for this address. False once the hourly limit is used up."""
    key = "ff:reset:" + hashlib.sha256(email.encode()).hexdigest()  # no plain email addresses in Redis
    try:
        count = _client().incr(key)
        if count == 1:
            _client().expire(key, 3600)
    except redis.RedisError:
        print("Warning: Redis not reachable, password reset limit skipped.")
        return True
    return count <= RESET_REQUESTS_PER_HOUR
