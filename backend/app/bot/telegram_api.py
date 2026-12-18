"""
Small helpers that call the Telegram Bot API directly with httpx.
The bot token is part of the URL, so never log these URLs or the full text of an httpx error.
"""

from typing import Any

import httpx

from app.bot import fake_telegram
from app.config import load_settings

_TIMEOUT = httpx.Timeout(10.0)


def _url(method: str) -> str:
    settings = load_settings()
    return f"{settings.telegram_api_base}/bot{settings.telegram_bot_token}/{method}"


async def send_message(chat_id: int, text: str) -> None:
    if fake_telegram.is_fake(chat_id):  # FR-53: a Test Telegram account, shown on the website instead
        fake_telegram.bot_said(chat_id, text)
        return
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(_url("sendMessage"), json={"chat_id": chat_id, "text": text})
        response.raise_for_status()


async def send_keyboard(chat_id: int, text: str, reply_markup: dict[str, Any]) -> None:
    """A message with buttons under the typing box (e.g. "Share my phone number", FR-47) or removing them."""
    if fake_telegram.is_fake(chat_id):
        fake_telegram.bot_said(chat_id, text, reply_markup)
        return
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        response = await client.post(_url("sendMessage"),
                                     json={"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        response.raise_for_status()


async def send_typing(chat_id: int) -> None:
    """Shows "typing..." for a few seconds while the AI works. Failing here must not stop the reply."""
    if fake_telegram.is_fake(chat_id):
        return
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            await client.post(_url("sendChatAction"), json={"chat_id": chat_id, "action": "typing"})
    except httpx.HTTPError:
        pass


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


class FileTooLarge(Exception):
    """The file is bigger than we accept."""


async def download_file(file_id: str, max_bytes: int) -> bytes:
    """Downloads a file a resident sent. Stops as soon as it is bigger than max_bytes."""
    if file_id.startswith("fake-"):  # FR-53: sent from the Test Telegram page
        data = fake_telegram.load_file(file_id)
        if data is None:
            raise FileTooLarge  # expired (15 minutes): handled like a file that cannot be used
        if len(data) > max_bytes:
            raise FileTooLarge
        return data
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        response = await client.post(_url("getFile"), json={"file_id": file_id})
        response.raise_for_status()
        info = response.json()["result"]
        if info.get("file_size", 0) > max_bytes:
            raise FileTooLarge
        settings = load_settings()
        file_url = f"{settings.telegram_api_base}/file/bot{settings.telegram_bot_token}/{info['file_path']}"
        data = bytearray()
        async with client.stream("GET", file_url) as download:
            download.raise_for_status()
            async for chunk in download.aiter_bytes():
                data += chunk
                if len(data) > max_bytes:
                    raise FileTooLarge
        return bytes(data)
