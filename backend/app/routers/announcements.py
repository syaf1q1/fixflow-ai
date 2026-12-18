"""Announcements (FR-49): the JMB or office writes once; every resident of the property linked to the bot gets it on
Telegram (water cut, lift servicing, AGM). Residents can read the latest ones with /announcements.

Day 11: each announcement has a category (general, maintenance, emergency, holiday, facilities, meeting, security),
can be sent now or at a later time (the backend's regular check sends it, send_due), and HQ gets a notification.
"Delivered" is how many residents Telegram accepted it for."""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app import notifications
from app.audit import audit
from app.bot.telegram_api import send_message
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.properties import current_property

logger = logging.getLogger(__name__)
office = require_roles("staff", "admin")
router = APIRouter(prefix="/announcements", tags=["announcements"])
PAUSE_SECONDS = 0.05  # Telegram allows about 30 messages a second; stay well below
Category = Literal["general", "maintenance", "emergency", "holiday", "facilities", "meeting", "security"]
ICONS = {"general": "📢", "maintenance": "🛠️", "emergency": "🚨", "holiday": "🏢", "facilities": "🏊", "meeting": "🗓️",
         "security": "🛡️"}
_RECIPIENTS = ("SELECT r.telegram_chat_id FROM residents r JOIN units u ON u.id = r.unit_id WHERE u.property_id = :p "
               "AND r.left_at IS NULL AND r.telegram_chat_id > 0")
_REACH = f"SELECT count(*) FROM ({_RECIPIENTS}) x"
_DUE = ("UPDATE announcements a SET sent_at = now() FROM properties p WHERE p.id = a.property_id "
        "AND a.sent_at IS NULL AND a.send_at <= now() RETURNING a.id, a.property_id, a.title, a.body, a.category, "
        "p.name")


@router.get("")
def list_announcements(conn: Connection = Depends(get_db), user: CurrentUser = Depends(office),
                       property_id: int = Depends(current_property)) -> dict[str, Any]:
    rows = conn.execute(text("SELECT a.id, a.title, a.body, a.category, a.send_at, a.sent_at, a.created_at, "
                             "a.sent_count, a.failed_count, s.email AS by "
                             "FROM announcements a LEFT JOIN staff_users s ON s.id = a.created_by "
                             "WHERE a.property_id = :p ORDER BY coalesce(a.send_at, a.created_at) DESC LIMIT 50"),
                        {"p": property_id})
    reach = conn.execute(text(_REACH), {"p": property_id}).scalar()
    return {"items": [dict(r) for r in rows.mappings()], "residents_on_telegram": reach}


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field(min_length=3, max_length=2000)
    category: Category = "general"
    send_at: datetime | None = Field(default=None, description="Later sending time; empty = now")


def message_text(name: str, title: str, body: str, category: str) -> str:
    return f"{ICONS.get(category, '📢')} {name}: {title}\n\n{body}"


def save(conn: Connection, property_id: int, title: str, body: str, category: str, user_id: int | None,
         send_at: datetime | None = None) -> tuple[int, str]:
    """Saves the announcement (sent now unless send_at is later) and tells HQ. Returns (id, Telegram text)."""
    name = conn.execute(text("SELECT name FROM properties WHERE id = :p"), {"p": property_id}).scalar_one()
    later = send_at is not None and send_at > datetime.now(timezone.utc)
    announcement_id = conn.execute(text(
        "INSERT INTO announcements (property_id, title, body, created_by, category, send_at, sent_at) "
        "VALUES (:p, :t, :b, :u, :c, :s, CASE WHEN :later THEN NULL ELSE now() END) RETURNING id"),
        {"p": property_id, "t": title, "b": body, "u": user_id, "c": category, "s": send_at if later else None,
         "later": later}).scalar_one()
    when = f" (scheduled {send_at.astimezone(timezone.utc):%d %b %H:%M} UTC)" if later else ""
    notifications.add(conn, property_id, "announcement", f"{name}: announcement to residents{when}", title,
                      "/announcements")
    return announcement_id, message_text(name, title, body, category)


async def deliver(announcement_id: int, property_id: int, message: str) -> None:
    """Runs after the answer: sends to each resident, then saves how many got it."""
    with get_engine().connect() as conn:
        chats = list(conn.execute(text(_RECIPIENTS), {"p": property_id}).scalars())
    sent = failed = 0
    for chat_id in chats:
        try:
            await send_message(chat_id, message)
            sent += 1
        except httpx.HTTPError:
            failed += 1  # blocked the bot, deleted their account...
        await asyncio.sleep(PAUSE_SECONDS)
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE announcements SET sent_count = :s, failed_count = :f, "
                          "sent_at = coalesce(sent_at, now()) WHERE id = :i"),
                     {"s": sent, "f": failed, "i": announcement_id})
    logger.info("Announcement %s: %s sent, %s failed", announcement_id, sent, failed)


async def send_due() -> int:
    """From the backend's regular check: sends the scheduled announcements whose time has come (each once)."""
    with get_engine().begin() as conn:
        due = conn.execute(text(_DUE)).mappings().all()
    for a in due:
        await deliver(a["id"], a["property_id"], message_text(a["name"], a["title"], a["body"], a["category"]))
    return len(due)


@router.post("", status_code=201)
def announce(body: AnnouncementIn, background: BackgroundTasks, user: CurrentUser = Depends(office),
             property_id: int = Depends(current_property)) -> dict[str, Any]:
    with get_engine().begin() as conn:
        announcement_id, message = save(conn, property_id, body.title.strip(), body.body.strip(), body.category,
                                        user.id, body.send_at)
        reach = conn.execute(text(_REACH), {"p": property_id}).scalar()
        scheduled = conn.execute(text("SELECT sent_at IS NULL FROM announcements WHERE id = :i"),
                                 {"i": announcement_id}).scalar()
        audit(conn, user.role, user.id, "schedule_announcement" if scheduled else "announce",
              f"announcement:{announcement_id}")
    if not scheduled:
        background.add_task(deliver, announcement_id, property_id, message)
    return {"id": announcement_id, "sending_to": reach, "scheduled": bool(scheduled)}


@router.post("/{announcement_id}/cancel")
def cancel(announcement_id: int, user: CurrentUser = Depends(office),
           property_id: int = Depends(current_property)) -> dict[str, Any]:
    """A scheduled announcement that has not gone out yet can be withdrawn."""
    with get_engine().begin() as conn:
        gone = conn.execute(text("DELETE FROM announcements WHERE id = :i AND property_id = :p AND sent_at IS NULL "
                                 "RETURNING id"), {"i": announcement_id, "p": property_id}).scalar()
        if gone is None:
            raise HTTPException(status_code=409, detail="Only a scheduled announcement that has not been sent can be cancelled.")
        audit(conn, user.role, user.id, "cancel_announcement", f"announcement:{announcement_id}")
    return {"id": announcement_id, "cancelled": True}
