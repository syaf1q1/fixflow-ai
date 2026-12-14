"""
Small helpers that call the Telegram Bot API directly with httpx.
The bot token is part of the URL, so never log these URLs or the full text of an httpx error.
"""

from typing import Any

import httpx

from app.config import load_settings

_TIMEOUT = httpx.Timeout(10.0)


def _url(method: str) -> str:
    return f"https://api.telegram.org/bot{load_settings().telegram_bot_token}/{method}"


async def send_message(chat_id: int, text: str) -> None:
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(_url("sendMessage"), json={"chat_id": chat_id, "text": text})
        response.raise_for_status()


async def get_updates(offset: int, wait_seconds: int = 25) -> list[dict[str, Any]]:
    """Long polling: waits up to wait_seconds for new messages. Used only by app.bot.polling (development)."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(wait_seconds + 10)) as client:
        response = await client.post(
            _url("getUpdates"),
            json={"offset": offset, "timeout": wait_seconds, "allowed_updates": ["message"]},
        )
        response.raise_for_status()
        return response.json()["result"]


async def delete_webhook() -> None:
    """Polling and a webhook cannot run at the same time, so polling removes any webhook first."""
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(_url("deleteWebhook"))
        response.raise_for_status()


# TODO (Day 2, step 5): get_file(file_id) to download a resident's photo (check size and type before saving).