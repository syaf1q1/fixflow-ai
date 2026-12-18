"""Test Telegram (FR-53): pretend residents chat with the bot from the staff website, without real Telegram accounts.

- Switched on only with FAKE_TELEGRAM=on in .env (off by default; leave it off on a real server).
- Test accounts have Telegram IDs from FAKE_BASE up. Telegram promises real IDs stay below 2**52, so a test account can
  never be a real person. Everything the bot sends to these IDs (replies, staff updates, booking decisions, reminders)
  is kept in Redis for the Test Telegram page instead of going to Telegram (app/bot/telegram_api.py checks is_fake).
- Files the tester "sends" (photo, voice, video) wait in Redis for 15 minutes under a made-up file id, exactly where
  the bot would otherwise download them from Telegram.
"""

import json
import time
import uuid
from typing import Any

import redis

from app.config import load_settings

FAKE_BASE = 2**52  # 4 503 599 627 370 496: above every real Telegram ID
MAX_ACCOUNTS = 999
KEEP_MESSAGES = 300
KEEP_DAYS = 14
FILE_SECONDS = 15 * 60
_CHAT = "fixflow:fake_tg:chat:{}"
_FILE = "fixflow:fake_tg:file:{}"
_NAMES = "fixflow:fake_tg:names"
_READ = "fixflow:fake_tg:read"  # test account number -> when its chat was last opened (unread badges)


def enabled() -> bool:
    import os  # noqa: PLC0415

    return os.getenv("FAKE_TELEGRAM", "off").strip().lower() == "on"


def is_fake(chat_id: int | None) -> bool:
    return chat_id is not None and FAKE_BASE < int(chat_id) <= FAKE_BASE + MAX_ACCOUNTS


def account_id(number: int) -> int:
    """Test account 1 -> FAKE_BASE + 1 (used as both the Telegram user id and the chat id)."""
    if not 1 <= number <= MAX_ACCOUNTS:
        raise ValueError("Test accounts are numbered 1 to 999.")
    return FAKE_BASE + number


def _client() -> redis.Redis:
    return redis.Redis.from_url(load_settings().redis_url)


def _add(chat_id: int, entry: dict[str, Any]) -> None:
    key = _CHAT.format(chat_id)
    client = _client()
    client.rpush(key, json.dumps({**entry, "at": time.time()}, ensure_ascii=False))
    client.ltrim(key, -KEEP_MESSAGES, -1)
    client.expire(key, KEEP_DAYS * 86400)


def bot_said(chat_id: int, text: str, keyboard: dict[str, Any] | None = None) -> None:
    """What the bot sent: the text and the buttons under it (e.g. "Share my phone number")."""
    buttons = [b.get("text", "") for row in (keyboard or {}).get("keyboard", []) for b in row]
    _add(chat_id, {"from": "bot", "text": text, "buttons": buttons,
                   "share_phone": any(b.get("request_contact") for row in (keyboard or {}).get("keyboard", []) for b in row)})


def resident_said(chat_id: int, text: str, kind: str = "text") -> None:
    _add(chat_id, {"from": "resident", "text": text, "kind": kind})


def history(chat_id: int) -> list[dict[str, Any]]:
    return [json.loads(item) for item in _client().lrange(_CHAT.format(chat_id), 0, -1)]


def clear(chat_id: int) -> None:
    _client().delete(_CHAT.format(chat_id))


def keep_file(data: bytes) -> str:
    file_id = "fake-" + uuid.uuid4().hex
    _client().set(_FILE.format(file_id), data, ex=FILE_SECONDS)
    return file_id


def load_file(file_id: str) -> bytes | None:
    return _client().get(_FILE.format(file_id))


def names() -> dict[int, str]:
    """Test account number -> the name the tester gave it."""
    return {int(k): v.decode() for k, v in _client().hgetall(_NAMES).items()}


def set_name(number: int, name: str) -> None:
    _client().hset(_NAMES, str(number), name[:40])


def forget(number: int) -> None:
    _client().hdel(_NAMES, str(number))
    _client().hdel(_READ, str(number))
    clear(account_id(number))


def mark_read(number: int) -> None:
    """The tester opened this chat: everything in it counts as read (kept in Redis, so it survives a refresh)."""
    _client().hset(_READ, str(number), str(time.time()))


def unread_counts() -> dict[int, int]:
    """Test account number -> bot messages (replies, staff updates, booking decisions, announcements) not yet seen."""
    client = _client()
    seen = {int(k): float(v) for k, v in client.hgetall(_READ).items()}
    counts = {}
    for number in names():
        if number not in seen:  # a chat from before unread badges existed: start counting from now
            mark_read(number)
            seen[number] = time.time()
        since = seen[number]
        counts[number] = sum(1 for item in client.lrange(_CHAT.format(account_id(number)), 0, -1)
                             if (m := json.loads(item))["from"] == "bot" and m.get("at", 0) > since)
    return counts
