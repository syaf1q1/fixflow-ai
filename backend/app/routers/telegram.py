"""Telegram webhook. Telegram sends every resident message here as JSON (an "Update")."""

import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request

from app.config import load_settings
from app.bot.handlers import handle_update
from app.security.telegram_auth import is_valid_telegram_secret

router = APIRouter(prefix="/telegram", tags=["telegram"])
logger = logging.getLogger(__name__)

async def handle_safely(update: dict[str, Any]) -> None:
    """Runs after Telegram already has its answer. Errors are logged, never sent back to Telegram."""
    try:
        await handle_update(update)
    except Exception as error:  # noqa: BLE001
        # Log the type only: Telegram errors contain the bot token in the URL.
        logger.error("Telegram update failed: %s", type(error).__name__)


@router.post("/webhook")
async def webhook(
    request: Request,
    background: BackgroundTasks,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, Any]:
    # 1. Check the secret token first, so fake requests never reach our code (NFR-06).
    if not is_valid_telegram_secret(x_telegram_bot_api_secret_token, load_settings().telegram_webhook_secret):
        raise HTTPException(status_code=403, detail="Forbidden")

    update = await request.json()

    # Used when HuniOne runs online. On the laptop, app/bot/polling.py calls handle_update instead.
    # 2. Answer Telegram at once and do the work afterwards. The AI takes about 5 seconds; if the webhook waited,
    #    Telegram would give up and send the same message again (load test, Day 6: 5.1 s -> about 0.03 s).
    background.add_task(handle_safely, update)
    return {"ok": True}
