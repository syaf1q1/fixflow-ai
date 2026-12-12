"""Telegram webhook. Telegram sends every resident message here as JSON (an "Update")."""

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from app.config import load_settings
from app.security.telegram_auth import is_valid_telegram_secret

router = APIRouter(prefix="/telegram", tags=["telegram"])


@router.post("/webhook")
async def webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, Any]:
    # 1. Check the secret token first, so fake requests never reach our code (NFR-06).
    if not is_valid_telegram_secret(x_telegram_bot_api_secret_token, load_settings().telegram_webhook_secret):
        raise HTTPException(status_code=403, detail="Forbidden")

    update = await request.json()

    # TODO (Day 2): pass the update to app.bot.handlers.handle_update(update, db)
    #   - /start  -> registration (unit number + one-time code, FR-01)
    #   - text    -> new complaint (FR-02), rate limited per Telegram user (NFR-08)
    #   - photo   -> attach to the latest complaint (FR-03)
    #   - /status -> the resident's own complaints only (FR-04, NFR-01)
    _ = update

    # Always answer 200 quickly, or Telegram will resend the same update.
    return {"ok": True}
