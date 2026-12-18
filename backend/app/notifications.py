"""FR-57: the HQ notification centre. Each branch event (an emergency ticket, an escalated ticket, an office holiday,
the office reopening, an announcement to residents) becomes one notification. The management company (HQ) sees every
property's; JMB admins and staff see their own property's. Each login keeps its own read/unread state."""

import logging

from sqlalchemy import Connection, text

from app.db import get_engine

logger = logging.getLogger(__name__)
URGENT = {"emergency", "escalated"}  # shown apart from general news, in red


def add(conn: Connection, property_id: int | None, category: str, title: str, body: str = "",
        link: str | None = None) -> int:
    return conn.execute(text(
        "INSERT INTO notifications (property_id, category, urgent, title, body, link) "
        "VALUES (:p, :c, :u, :t, :b, :l) RETURNING id"),
        {"p": property_id, "c": category, "u": category in URGENT, "t": title[:200], "b": body[:1000],
         "l": link}).scalar_one()


def add_for_ticket(complaint_id: int, category: str, title: str) -> None:
    """From the bot or a background check: its own transaction, and a failure never stops the resident's reply."""
    try:
        with get_engine().begin() as conn:
            row = conn.execute(text(
                "SELECT c.property_id, p.name, left(coalesce(c.text_en, c.text), 140) AS words FROM complaints c "
                "JOIN properties p ON p.id = c.property_id WHERE c.id = :c"), {"c": complaint_id}).one_or_none()
            if row is None:
                return
            add(conn, row.property_id, category, f"{row.name}: {title}", row.words or "", f"/complaints/{complaint_id}")
    except Exception as error:  # noqa: BLE001 - a notification must never break the bot
        logger.warning("Notification for complaint %s not saved: %s", complaint_id, type(error).__name__)
