"""NFR-08: message flood limit and wrong-code limit per Telegram user. Uses the Docker Redis (skipped if down)."""

import asyncio

import pytest
import redis

from app import ratelimit
from app.bot import handlers
from app.bot.handlers import MESSAGES, reply_for
from app.config import load_settings
from app.db import get_engine

USER = 900000031  # fake Telegram user id


@pytest.fixture(autouse=True)
def clean_redis(monkeypatch):
    # Same clock minute for the whole test, so it never fails by running across a minute boundary.
    monkeypatch.setattr(ratelimit.time, "time", lambda: 1_800_000_000.0)
    try:
        ratelimit.reset(USER)
    except redis.RedisError:
        pytest.skip("Redis not running")
    yield
    ratelimit.reset(USER)


def test_message_limit_warns_once_then_ignores():
    limit = load_settings().messages_per_minute
    decisions = [ratelimit.check_message(USER) for _ in range(limit + 3)]
    assert decisions == ["ok"] * limit + ["warn", "ignore", "ignore"]


def test_flooding_user_gets_one_warning_and_nothing_is_saved(monkeypatch):
    sent = []

    async def fake_send(chat_id, message):
        sent.append(message)

    monkeypatch.setattr(handlers, "send_message", fake_send)
    limit = load_settings().messages_per_minute
    update = {"message": {"chat": {"id": USER, "type": "private"}, "from": {"id": USER}, "text": "lift broken"}}
    for _ in range(limit + 3):
        asyncio.run(handlers.handle_update(update))
    # USER is not registered: the first `limit` messages get "not registered", then one warning, then silence.
    assert sent == [MESSAGES["not_registered"]] * limit + [MESSAGES["too_many"]]


def test_five_wrong_codes_block_registration():
    with get_engine().begin() as conn:
        replies = [reply_for(conn, USER, USER, "A-01-01 AAAA-AAAA") for _ in range(ratelimit.MAX_WRONG_CODES + 1)]
    assert replies == [MESSAGES["wrong_code"]] * ratelimit.MAX_WRONG_CODES + [MESSAGES["too_many_codes"]]
    assert ratelimit.codes_blocked(USER)


def test_redis_down_does_not_stop_the_bot(monkeypatch):
    class BrokenRedis:
        def __getattr__(self, name):
            def fail(*args, **kwargs):
                raise redis.ConnectionError("down")
            return fail

    with monkeypatch.context() as patch:  # broken only inside this block, so the clean-up can use the real Redis
        patch.setattr(ratelimit, "_client", lambda: BrokenRedis())
        assert ratelimit.check_message(USER) == "ok"
        assert ratelimit.codes_blocked(USER) is False
        ratelimit.record_wrong_code(USER)  # no error
