"""Small helpers that call the Telegram Bot API directly with httpx.

The bot token is part of the URL, so never log these URLs.
"""

import httpx

from app.config import load_settings

_TIMEOUT = httpx.Timeout(10.0)


def _url(method: str) -> str:
    return f"https://api.telegram.org/bot{load_settings().telegram_bot_token}/{method}"


async def send_message(chat_id: int, text: str) -> None:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(_url("sendMessage"), json={"chat_id": chat_id, "text": text})
        response.raise_for_status()


# TODO (Day 2): get_file(file_id) to download a resident's photo (check size and type before saving).
