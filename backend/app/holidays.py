"""FR-56: branch office holidays. A JMB admin (or HQ) closes a property's management office for some days.

While it is closed, residents can still report problems on Telegram: emergencies go to the guardhouse at once as
always, normal complaints are received and wait for the office, bookings and ticket tracking keep working. The bot adds
a short "office closed, reopens on ..." note to its replies, and /contact shows it. Ticket deadlines do not change.
HQ gets a notification when a holiday is set, and again when the office reopens."""

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from app import notifications
from app.db import get_engine

MALAYSIA_TIME = timezone(timedelta(hours=8))
ACTIVE = "h.cancelled_at IS NULL"
_ON_DAY = ("SELECT h.id, h.title, h.starts_on, h.ends_on, h.reopens_on, h.emergency_phone FROM property_holidays h "
           f"WHERE h.property_id = :p AND {ACTIVE} AND h.starts_on <= :d AND h.ends_on >= :d "
           "ORDER BY h.ends_on DESC LIMIT 1")
_REOPENING = ("SELECT h.id, h.property_id, h.title, h.reopens_on, p.name FROM property_holidays h "
              f"JOIN properties p ON p.id = h.property_id WHERE {ACTIVE} AND h.reopened_notice_at IS NULL "
              "AND h.reopens_on <= :d AND h.starts_on <= :d")


def today() -> date:
    return datetime.now(MALAYSIA_TIME).date()


def day_text(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def closed_on(conn: Connection, property_id: int, day: date | None = None) -> dict[str, Any] | None:
    """The holiday that closes this property's office on that day (today by default), or None when it is open."""
    row = conn.execute(text(_ON_DAY), {"p": property_id, "d": day or today()}).mappings().one_or_none()
    return dict(row) if row else None


def closed_note(conn: Connection, property_id: int) -> str:
    """The line the bot adds to its replies while the office is closed (Malay, then English), or ""."""
    holiday = closed_on(conn, property_id)
    if holiday is None:
        return ""
    reopens = day_text(holiday["reopens_on"])
    return (f"🏢 Pejabat pengurusan ditutup ({holiday['title']}) dan dibuka semula pada {reopens}. Aduan biasa diterima "
            "dan akan diuruskan apabila pejabat dibuka; kecemasan tetap diuruskan segera.\n"
            f"The management office is closed ({holiday['title']}) and reopens on {reopens}. Normal complaints are "
            "received and handled when it reopens; emergencies are still handled at once.")


def note_for_complaint(complaint_id: int) -> str:
    with get_engine().connect() as conn:
        property_id = conn.execute(text("SELECT property_id FROM complaints WHERE id = :c"), {"c": complaint_id}).scalar()
        return closed_note(conn, property_id) if property_id else ""


def resident_notice(name: str, title: str, starts_on: date, ends_on: date, reopens_on: date, phone: str) -> str:
    """The Telegram announcement residents get when the holiday is set."""
    when = day_text(starts_on) if starts_on == ends_on else f"{day_text(starts_on)} – {day_text(ends_on)}"
    return (f"Pejabat Pengurusan {name} akan ditutup pada {when} ({title}). Operasi biasa disambung pada "
            f"{day_text(reopens_on)}. Anda masih boleh menghantar aduan melalui bot ini; aduan kecemasan tetap aktif. "
            f"Kecemasan: {phone}\n\n"
            f"Dear residents, the {name} Management Office will be closed on {when} for {title}. Normal operations "
            f"resume on {day_text(reopens_on)}. You may continue submitting complaints through HuniOne; emergency "
            f"reports remain active. Emergency: {phone}\n\nTerima kasih / Thank you for your understanding.")


def hq_notice(name: str, title: str, starts_on: date, ends_on: date, reopens_on: date, by: str) -> str:
    when = day_text(starts_on) if starts_on == ends_on else f"{day_text(starts_on)} to {day_text(ends_on)}"
    return (f"{name} Management Office will be closed on {when} for {title}. Operations resume on "
            f"{day_text(reopens_on)}. Submitted by {by}.")


def run_reopenings(day: date | None = None) -> int:
    """From the backend's regular check: tell HQ once when a branch office has reopened after its holiday."""
    day = day or today()
    with get_engine().begin() as conn:
        rows = conn.execute(text(_REOPENING), {"d": day}).mappings().all()
        for r in rows:
            notifications.add(conn, r["property_id"], "reopened", f"{r['name']}: office reopened",
                              f"The management office is open again after {r['title']} ({day_text(r['reopens_on'])}).",
                              "/holidays")
            conn.execute(text("UPDATE property_holidays SET reopened_notice_at = now() WHERE id = :i"), {"i": r["id"]})
    return len(rows)
