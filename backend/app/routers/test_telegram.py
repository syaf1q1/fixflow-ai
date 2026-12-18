"""Fake Telegram (FR-53): a separate little website, http://localhost:8000/fake-telegram, where pretend residents chat
with the bot. It is NOT part of the staff website and needs no staff login.

Only when FAKE_TELEGRAM=on in .env, and only from this computer (127.0.0.1). Every message goes through the SAME bot code
as real Telegram (app/bot/handlers.handle_update): registration with a code or "Share my phone number", complaints,
photos, voice notes, videos, bookings, Mandarin and Tamil. The bot's answers to test accounts are kept for this page
(app/bot/fake_telegram.py), so nothing is sent to Telegram. Use it to try several residents in several properties.
"""

import base64
import binascii
import time
from typing import Any, Literal

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.bot import fake_telegram, handlers
from app.db import get_engine

PAGE = Path(__file__).resolve().parents[1] / "static" / "fake_telegram.html"
LOCAL = {"127.0.0.1", "::1", "localhost"}


def allowed(request: Request) -> None:
    """Switched on, and asked from this computer: anyone who can use it can pretend to be any test resident."""
    if not fake_telegram.enabled():
        raise HTTPException(status_code=404, detail="Fake Telegram is off (FAKE_TELEGRAM=on in .env turns it on).")
    if (request.client.host if request.client else "") not in LOCAL:
        raise HTTPException(status_code=403, detail="Fake Telegram only works on the computer running HuniOne.")


page = APIRouter(tags=["fake telegram"], dependencies=[Depends(allowed)])


@page.get("/fake-telegram", response_class=HTMLResponse, include_in_schema=False)
def fake_telegram_site() -> HTMLResponse:
    return HTMLResponse(PAGE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


router = APIRouter(prefix="/fake-telegram/api", tags=["fake telegram"], dependencies=[Depends(allowed)])

_WHO = (
    "SELECT r.telegram_user_id, u.unit_no, p.name AS property, rp.full_name FROM residents r "
    "JOIN units u ON u.id = r.unit_id JOIN properties p ON p.id = u.property_id "
    "LEFT JOIN resident_profiles rp ON rp.resident_id = r.id AND rp.moved_out_at IS NULL "
    "WHERE r.telegram_user_id > :low AND r.telegram_user_id <= :high AND r.left_at IS NULL"
)


@router.get("")
def accounts() -> dict[str, Any]:
    """The test accounts, with the unit and property each one is registered in (if any)."""
    with get_engine().connect() as conn:
        rows = conn.execute(text(_WHO), {"low": fake_telegram.FAKE_BASE,
                                         "high": fake_telegram.FAKE_BASE + fake_telegram.MAX_ACCOUNTS}).mappings().all()
    where = {r["telegram_user_id"] - fake_telegram.FAKE_BASE: r for r in rows}
    unread = fake_telegram.unread_counts()
    return {"accounts": [
        {"number": n, "name": name, "unit": where[n]["unit_no"] if n in where else None,
         "property": where[n]["property"] if n in where else None,
         "profile": where[n]["full_name"] if n in where else None, "unread": unread.get(n, 0)}
        for n, name in sorted(fake_telegram.names().items())], "unread": sum(unread.values())}


@router.get("/unread")
def unread_total() -> dict[str, int]:
    """For the staff website's Telegram Simulator button: unread bot messages over all test accounts."""
    counts = fake_telegram.unread_counts()
    return {"unread": sum(counts.values()), "chats": sum(1 for c in counts.values() if c)}


class NewAccount(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@router.post("")
def add_account(body: NewAccount) -> dict[str, Any]:
    taken = fake_telegram.names()
    number = next((n for n in range(1, fake_telegram.MAX_ACCOUNTS + 1) if n not in taken), None)
    if number is None:
        raise HTTPException(status_code=409, detail="All 999 test accounts are in use.")
    fake_telegram.set_name(number, body.name.strip())
    fake_telegram.mark_read(number)  # a new chat starts with nothing unread
    return {"number": number, "name": body.name.strip()}


@router.delete("/{number}")
def remove_account(number: int) -> dict[str, Any]:
    """Removes the test account from Fake Telegram (its chat). The resident record, tickets and bookings stay: move
    the resident out on the staff website's Residents page if needed."""
    fake_telegram.account_id(number)
    fake_telegram.forget(number)
    return {"number": number, "removed": True}


@router.get("/{number}/messages")
def messages(number: int, peek: bool = False) -> list[dict[str, Any]]:
    """The chat. Opening it marks it read, unless peek=true (the page checking for new messages in the background)."""
    chat = fake_telegram.history(fake_telegram.account_id(number))
    if not peek:
        fake_telegram.mark_read(number)
    return chat


@router.delete("/{number}/messages")
def clear_messages(number: int) -> dict[str, bool]:
    fake_telegram.clear(fake_telegram.account_id(number))
    return {"cleared": True}


class SendIn(BaseModel):
    kind: Literal["text", "contact", "photo", "voice", "video"] = "text"
    text: str = Field(default="", max_length=4000)  # the message, or the caption of a photo/video
    phone: str = Field(default="", max_length=30)  # for "Share my phone number"
    file_base64: str = Field(default="", max_length=28_000_000)  # 20 MB file at most, like real Telegram for bots
    file_name: str = Field(default="", max_length=100)


@router.post("/{number}/send")
async def send(number: int, body: SendIn) -> list[dict[str, Any]]:
    """Sends one message as the test resident, waits for the bot, and returns the whole chat."""
    tg = fake_telegram.account_id(number)
    name = fake_telegram.names().get(number)
    if name is None:
        raise HTTPException(status_code=404, detail="No such test account.")
    message: dict[str, Any] = {"message_id": int(time.time() * 1000) % 2**31, "date": int(time.time()),
                               "chat": {"id": tg, "type": "private"}, "from": {"id": tg, "first_name": name}}
    if body.kind == "text":
        if not body.text.strip():
            raise HTTPException(status_code=422, detail="Type a message.")
        message["text"] = body.text.strip()
        shown = body.text.strip()
    elif body.kind == "contact":
        if not body.phone.strip():
            raise HTTPException(status_code=422, detail="Type the phone number to share.")
        message["contact"] = {"user_id": tg, "phone_number": body.phone.strip(), "first_name": name}
        shown = f"📱 Shared phone number {body.phone.strip()}"
    else:
        try:
            data = base64.b64decode(body.file_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=422, detail="The file could not be read.") from None
        if not data:
            raise HTTPException(status_code=422, detail="Choose or record a file first.")
        file_id = fake_telegram.keep_file(data)
        caption = body.text.strip()
        if caption:
            message["caption"] = caption
        if body.kind == "photo":
            message["photo"] = [{"file_id": file_id, "file_size": len(data), "width": 1280, "height": 960}]
        else:
            message[body.kind] = {"file_id": file_id, "file_size": len(data), "duration": 0,
                                  "file_name": body.file_name or ("voice.webm" if body.kind == "voice" else "video.mp4")}
        icon = {"photo": "📷 Photo", "voice": "🎤 Voice note", "video": "🎥 Video"}[body.kind]
        shown = f"{icon}{': ' + caption if caption else ''}"
    fake_telegram.resident_said(tg, shown, body.kind)
    await handlers.handle_update({"update_id": message["message_id"], "message": message})
    fake_telegram.mark_read(number)  # the tester is looking at this chat
    return fake_telegram.history(tg)
