"""Telegram webhook. Telegram sends every resident message here as JSON (an "Update")."""

import logging
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from app.config import load_settings
from app.bot.handlers import handle_update
from app.security.telegram_auth import is_valid_telegram_secret

router = APIRouter(prefix="/telegram", tags=["telegram"])
logger = logging.getLogger(__name__)

@router.post("/webhook")
async def webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, Any]:
    # 1. Check the secret token first, so fake requests never reach our code (NFR-06).
    if not is_valid_telegram_secret(x_telegram_bot_api_secret_token, load_settings().telegram_webhook_secret):
        raise HTTPException(status_code=403, detail="Forbidden")

    update = await request.json()

    # Used when FixFlow runs online. On the laptop, app/bot/polling.py calls handle_update instead.
    try:
        await handle_update(update)
    except Exception as error:  # noqa: BLE001
        # Log the type only: Telegram errors contain the bot token in the URL.
        logger.error("Telegram update failed: %s", type(error).__name__)

    _ = update

    # Always answer 200 quickly, or Telegram will resend the same update.
    return {"ok": True}
