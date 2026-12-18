"""Bookings in Google Calendar and by email, through Composio (FR-52).

When a booking is CONFIRMED (straight away, or when staff confirm it):
- an event is made in the management office's Google Calendar (COMPOSIO_CALENDAR_ID, default "primary") with the
  resident as a guest, so Google puts it in the resident's own Google Calendar and emails them the invitation.
  Staff and JMB admins see every booking in that calendar (share it with them in Google Calendar);
- the resident gets a confirmation email with the booking card (Gmail through Composio; without Composio the
  normal mailer, app/mailer.py, sends it).
When a confirmed booking is CANCELLED or REJECTED the event is removed (Google tells the guest).

The resident's email is the one they confirmed on the Residents page (FR-47). Residents registered only with a
unit code have no email: the event is still made, without a guest, so the office sees it.

Setup (once): COMPOSIO_API_KEY and COMPOSIO_USER_ID in .env, then `python -m app.connect_google` and open the two
links it prints with the management office's Google account. Without COMPOSIO_API_KEY this module only emails.
Calls run after the booking is saved; a failure is saved on the booking (staff see it and can retry) and the
backend retries failed ones every few minutes (at most MAX_ATTEMPTS times). Nothing here can undo a booking.
"""

import logging
import os
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

from app import bookings
from app.db import get_engine
from app.mailer import can_deliver, layout, send_email

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
TIMEZONE = "Asia/Kuala_Lumpur"
# Composio needs a tested tool version (docs.composio.dev, toolkit pages, Dec 2026). Change in .env if needed.
CALENDAR_VERSION = os.getenv("COMPOSIO_CALENDAR_VERSION", "20261207_00")
GMAIL_VERSION = os.getenv("COMPOSIO_GMAIL_VERSION", "20261216_01")

_BOOKING_SQL = """
SELECT b.id, b.status, b.starts_at, b.ends_at, b.guests, b.fee_rm, b.deposit_rm, b.calendar_event_id,
       b.calendar_status, b.emailed_at, b.sync_attempts, f.name AS facility, u.unit_no, p.name AS property,
       (SELECT rp.email FROM resident_profiles rp WHERE rp.resident_id = b.resident_id AND rp.moved_out_at IS NULL
          AND rp.email_verified_at IS NOT NULL ORDER BY rp.id DESC LIMIT 1) AS email
FROM bookings b JOIN facilities f ON f.id = b.facility_id JOIN residents r ON r.id = b.resident_id
JOIN units u ON u.id = r.unit_id JOIN properties p ON p.id = u.property_id
WHERE b.id = :b
"""
# Just confirmed (no event yet), or cancelled/rejected with an event still in the calendar.
_CHANGED = """
SELECT b.id FROM bookings b
WHERE ((b.status = 'confirmed' AND b.ends_at > now() AND b.calendar_status = 'none')
    OR (b.status IN ('cancelled', 'rejected') AND b.calendar_status = 'added'))
"""
_FOR_RESIDENT = _CHANGED + " AND b.resident_id = :r"
# Failed before (Composio or Gmail down): the backend tries again, at most MAX_ATTEMPTS times.
_RETRY = """
SELECT b.id FROM bookings b
WHERE b.sync_error IS NOT NULL AND b.sync_attempts < :most
  AND ((b.status = 'confirmed' AND b.ends_at > now()) OR (b.status IN ('cancelled', 'rejected') AND b.calendar_status = 'added'))
"""


class SyncError(Exception):
    """Composio or Google said no. The message is saved on the booking for staff."""


def composio_ready() -> bool:
    return bool(os.getenv("COMPOSIO_API_KEY", "").strip() and os.getenv("COMPOSIO_USER_ID", "").strip())


def execute(slug: str, arguments: dict[str, Any], version: str) -> Any:
    """One Composio tool call for the management office's connected Google account. Replaced in the tests."""
    from composio import Composio  # noqa: PLC0415 - only loaded when Composio is set up

    client = Composio(api_key=os.getenv("COMPOSIO_API_KEY"))
    result = client.tools.execute(slug, arguments, user_id=os.getenv("COMPOSIO_USER_ID"), version=version)
    result = dict(result) if not isinstance(result, dict) else result
    if not result.get("successful"):
        raise SyncError(str(result.get("error") or "Composio did not accept the call")[:300])
    return result.get("data")


def find_event_id(data: Any) -> str | None:
    """Composio returns Google's event inside "data" (sometimes under response_data): find its "id"."""
    if isinstance(data, dict):
        if isinstance(data.get("id"), str):
            return data["id"]
        for key in ("response_data", "event", "data"):
            found = find_event_id(data.get(key))
            if found:
                return found
    return None


def _local(moment: datetime) -> str:
    return moment.astimezone(bookings.MALAYSIA_TIME).strftime("%Y-%m-%dT%H:%M:%S")


def _card(conn: Connection, booking_id: int) -> str:
    """The same booking card the resident got in Telegram, with how to pay when there is a fee."""
    row = bookings.booking_row(conn, booking_id)
    card = bookings.details_text(row)
    if row.payment in ("unpaid", "receipt_sent"):
        card += "\n\n" + bookings.PAY_TEXT.format(ref=bookings.ref(booking_id))
    return card


def add_event(conn: Connection, row: Any) -> str:
    title = f"{bookings.ref(row.id)} {row.facility} – {row.unit_no}"
    arguments: dict[str, Any] = {
        "summary": title, "start_datetime": _local(row.starts_at), "end_datetime": _local(row.ends_at),
        "timezone": TIMEZONE, "calendar_id": os.getenv("COMPOSIO_CALENDAR_ID", "primary"),
        "location": f"{row.facility}, {row.property}", "description": _card(conn, row.id),
        "send_updates": "all", "create_meeting_room": False,
    }
    if row.email and can_deliver(row.email):
        arguments["attendees"] = [row.email]
    event_id = find_event_id(execute("GOOGLECALENDAR_CREATE_EVENT", arguments, CALENDAR_VERSION))
    if not event_id:
        raise SyncError("Google Calendar did not return the event id")
    return event_id


def remove_event(event_id: str) -> None:
    execute("GOOGLECALENDAR_DELETE_EVENT", {"event_id": event_id, "send_updates": "all",
                                            "calendar_id": os.getenv("COMPOSIO_CALENDAR_ID", "primary")},
            CALENDAR_VERSION)


def email_confirmation(conn: Connection, row: Any) -> None:
    subject = f"Booking confirmed: {bookings.ref(row.id)} {row.facility}"
    card = _card(conn, row.id)
    plain, html = layout(subject, [card, "You will also get a reminder in Telegram the day before."],
                         property_name=row.property)
    if composio_ready():
        execute("GMAIL_SEND_EMAIL", {"recipient_email": row.email, "subject": subject, "body": html,
                                     "is_html": True}, GMAIL_VERSION)
    else:
        send_email(row.email, subject, plain, html)


_SAVE = {  # each step's result, saved as soon as it is done
    "added": "UPDATE bookings SET calendar_status = 'added', calendar_event_id = :v WHERE id = :b",
    "off": "UPDATE bookings SET calendar_status = 'off' WHERE id = :b",
    "emailed": "UPDATE bookings SET emailed_at = :v WHERE id = :b",
    "removed": "UPDATE bookings SET calendar_status = 'removed' WHERE id = :b",
}


def _save(booking_id: int, step: str, value: Any = None) -> None:
    with get_engine().begin() as conn:
        conn.execute(text(_SAVE[step]), {"v": value, "b": booking_id})


def sync_booking(booking_id: int) -> dict[str, Any]:
    """Brings one booking's calendar event and email up to date. Each step is saved as soon as it is done, so a
    retry never makes a second event or a second email. Never raises."""
    done: dict[str, Any] = {"booking": bookings.ref(booking_id), "calendar": None, "emailed": False, "error": None}
    try:
        with get_engine().connect() as conn:
            row = conn.execute(text(_BOOKING_SQL), {"b": booking_id}).first()
            if row is None:
                return done
            done.update(calendar=row.calendar_status, emailed=row.emailed_at is not None)
            future = row.ends_at > datetime.now(bookings.MALAYSIA_TIME)
            if row.status == "confirmed" and future and row.calendar_status in ("none", "failed"):
                if composio_ready():
                    event_id = add_event(conn, row)
                    _save(booking_id, "added", event_id)
                    done["calendar"] = "added"
                else:
                    _save(booking_id, "off")  # no Composio: no calendar, email only
                    done["calendar"] = "off"
            if row.status == "confirmed" and future and row.emailed_at is None and row.email and can_deliver(row.email):
                email_confirmation(conn, row)
                _save(booking_id, "emailed", datetime.now(bookings.MALAYSIA_TIME))
                done["emailed"] = True
        if row.status in ("cancelled", "rejected") and row.calendar_status == "added" and row.calendar_event_id:
            remove_event(row.calendar_event_id)
            _save(booking_id, "removed")
            done["calendar"] = "removed"
        with get_engine().begin() as conn:
            conn.execute(text("UPDATE bookings SET sync_error = NULL, sync_attempts = sync_attempts + 1 WHERE id = :b"),
                         {"b": booking_id})
    except Exception as error:  # noqa: BLE001 - Composio, Google, SMTP: save it, never break the booking
        message = str(error)[:300] or type(error).__name__
        logger.warning("Booking %s: calendar/email failed (%s)", booking_id, type(error).__name__)
        with get_engine().begin() as conn:
            conn.execute(text("UPDATE bookings SET calendar_status = CASE WHEN calendar_status = 'none' THEN 'failed' "
                              "ELSE calendar_status END, sync_error = :m, sync_attempts = sync_attempts + 1 "
                              "WHERE id = :b"), {"m": message, "b": booking_id})
        done["error"] = message
    return done


def sync_resident(resident_id: int) -> int:
    """After a resident's Telegram message: their bookings that were just confirmed or cancelled."""
    with get_engine().connect() as conn:
        ids = list(conn.execute(text(_FOR_RESIDENT), {"r": resident_id}).scalars())
    for booking_id in ids:
        sync_booking(booking_id)
    return len(ids)


# Upcoming confirmed bookings made before the resident's email was known (no invite, no email yet).
_NOT_INVITED = """
SELECT b.id, b.calendar_event_id FROM bookings b
WHERE b.resident_id = :r AND b.status = 'confirmed' AND b.ends_at > now() AND b.emailed_at IS NULL
"""
_RESET = "UPDATE bookings SET calendar_status = 'none', calendar_event_id = NULL, sync_attempts = 0 WHERE id = :b"


def after_phone_linked(resident_id: int) -> int:
    """FR-47/52: the resident just linked their phone, so their email is known now. Bookings they made before get a
    fresh calendar event WITH them invited, and the confirmation email. Never raises."""
    try:
        with get_engine().connect() as conn:
            rows = conn.execute(text(_NOT_INVITED), {"r": resident_id}).all()
        for row in rows:
            if row.calendar_event_id:
                try:
                    remove_event(row.calendar_event_id)  # the old event had no guest
                except Exception as error:  # noqa: BLE001 - keep going; a stray office-only event is harmless
                    logger.warning("Booking %s: old event not removed (%s)", row.id, type(error).__name__)
            with get_engine().begin() as conn:
                conn.execute(text(_RESET), {"b": row.id})
            sync_booking(row.id)
        return len(rows)
    except Exception as error:  # noqa: BLE001
        logger.warning("Re-sync after phone link failed (%s)", type(error).__name__)
        return 0


def retry_failed() -> int:
    """From the backend's regular check: try failed ones again (never more than MAX_ATTEMPTS times)."""
    with get_engine().connect() as conn:
        ids = list(conn.execute(text(_RETRY), {"most": MAX_ATTEMPTS}).scalars())
    for booking_id in ids:
        sync_booking(booking_id)
    return len(ids)

