"""Facility bookings (FR-42, improvement guide item 9).

Residents book through Telegram:
    /book                          the facilities, opening hours and how to book
    /book hall 20/12/2026 18:00    ask for one slot (the slot length is set per facility)
    /bookings                      my coming bookings and their status
    /cancel BK-000012              cancel my own booking
Staff approve or reject requests on the website; the resident is told on Telegram with the booking number.

Rules (all in code, checked inside one transaction that locks the facility row):
- inside opening hours, on the slot grid, not in the past, at most 60 days ahead;
- not during a maintenance closure;
- a facility holds `capacity` CONFIRMED bookings per slot (1 = exclusive: hall, BBQ). Two residents may ask for the
  same exclusive slot, but only one can be confirmed; after a cancellation the slot is free again (unless closed).
- a facility without approval is confirmed at once when there is room; otherwise it waits for staff.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from app.audit import audit

MALAYSIA_TIME = timezone(timedelta(hours=8))
MAX_DAYS_AHEAD = 60
_BOOK = re.compile(r"^/book(?:@\w+)?\s+(\w+)\s+(\S+)\s+(\d{1,2})[:.](\d{2})\s*$", re.IGNORECASE)
_CANCEL = re.compile(r"^/cancel(?:@\w+)?\s+BK-?0*(\d{1,9})\s*$", re.IGNORECASE)

MESSAGES = {
    "list": ("Kemudahan / Facilities (masa Malaysia / Malaysia time):\n{lines}\n\n"
             "Tempah / Book: /book <kod/code> DD/MM/YYYY HH:MM\ncontoh / e.g. /book {example} {day} {hour}"),
    "usage": "Format: /book <kod/code> DD/MM/YYYY HH:MM – taip /book untuk senarai / type /book for the list.",
    "unknown": "Kemudahan tidak dijumpai / Facility not found. Taip /book untuk senarai / type /book for the list.",
    "requested": ("Permohonan {ref} diterima: {name}, {when}. Pejabat akan mengesahkan.\n"
                  "Request {ref} received: {name}, {when}. The office will confirm it."),
    "confirmed": ("Tempahan {ref} disahkan: {name}, {when}.\n"
                  "Booking {ref} confirmed: {name}, {when}. Cancel with /cancel {ref}."),
    "rejected": "Tempahan {ref} ({name}, {when}) ditolak / was rejected: {note}",
    "cancelled": "Tempahan {ref} dibatalkan / Booking {ref} cancelled.",
    "none": "Tiada tempahan akan datang / You have no coming bookings. Taip /book untuk menempah / type /book to book.",
    "not_yours": "Tempahan {ref} tidak dijumpai / Booking {ref} not found.",
}


class BookingError(Exception):
    """A booking rule was broken; the message is shown to the resident or staff member."""


def ref(booking_id: int) -> str:
    return f"BK-{booking_id:06d}"


def when_text(starts: datetime, ends: datetime) -> str:
    a, b = starts.astimezone(MALAYSIA_TIME), ends.astimezone(MALAYSIA_TIME)
    return f"{a:%a %d %b %Y, %H:%M}–{b:%H:%M}"


@dataclass(frozen=True)
class Slot:
    starts: datetime
    ends: datetime


def slot_for(facility: Any, day: date, hour: int, minute: int, now: datetime) -> Slot:
    """Checks the time against the facility's hours and slot grid; returns the slot or raises BookingError."""
    try:
        start_time = time(hour, minute)
    except ValueError:
        raise BookingError("Masa tidak sah / Not a valid time (HH:MM).") from None
    starts = datetime.combine(day, start_time, MALAYSIA_TIME)
    ends = starts + timedelta(minutes=facility.slot_minutes)
    opens = datetime.combine(day, facility.opens_at, MALAYSIA_TIME)
    closes = datetime.combine(day, facility.closes_at, MALAYSIA_TIME)
    if starts < opens or ends > closes:
        raise BookingError(f"{facility.name}: {facility.opens_at:%H:%M}–{facility.closes_at:%H:%M} sahaja / only.")
    if int((starts - opens).total_seconds() // 60) % facility.slot_minutes:
        raise BookingError(f"{facility.name}: slot {facility.slot_minutes} minit/minutes from {facility.opens_at:%H:%M}.")
    if starts <= now:
        raise BookingError("Masa itu sudah lepas / That time has passed.")
    if starts > now + timedelta(days=MAX_DAYS_AHEAD):
        raise BookingError(f"Paling awal {MAX_DAYS_AHEAD} hari / At most {MAX_DAYS_AHEAD} days ahead.")
    return Slot(starts, ends)


def check_room(conn: Connection, facility: Any, slot: Slot, ignore: int | None = None) -> None:
    """Raises BookingError when the slot is closed for maintenance or already full of confirmed bookings."""
    closure = conn.execute(text(
        "SELECT reason FROM facility_closures WHERE facility_id = :f AND starts_at < :e AND ends_at > :s LIMIT 1"),
        {"f": facility.id, "s": slot.starts, "e": slot.ends}).scalar()
    if closure:
        raise BookingError(f"{facility.name} ditutup / closed: {closure}")
    taken = conn.execute(text(
        "SELECT count(*) FROM bookings WHERE facility_id = :f AND status = 'confirmed' AND starts_at < :e "
        "AND ends_at > :s AND id IS DISTINCT FROM :i"),
        {"f": facility.id, "s": slot.starts, "e": slot.ends, "i": ignore}).scalar_one()
    if taken >= facility.capacity:
        raise BookingError(f"{facility.name} penuh pada masa itu / is full at that time.")


def _facility(conn: Connection, code: str, lock: bool = False) -> Any:
    return conn.execute(text("SELECT * FROM facilities WHERE lower(code) = lower(:c) AND active"
                             + (" FOR UPDATE" if lock else "")), {"c": code}).first()


def request(conn: Connection, resident: dict[str, Any], code: str, day: date, hour: int, minute: int,
            now: datetime | None = None) -> tuple[int, str]:
    """A resident's request. Returns (booking id, status). Locks the facility, so two requests are never both
    confirmed for one exclusive slot."""
    now = now or datetime.now(MALAYSIA_TIME)
    facility = _facility(conn, code, lock=True)
    if facility is None:
        raise BookingError(MESSAGES["unknown"])
    slot = slot_for(facility, day, hour, minute, now)
    mine = conn.execute(text("SELECT count(*) FROM bookings WHERE facility_id = :f AND resident_id = :r "
                             "AND status IN ('requested', 'confirmed') AND starts_at < :e AND ends_at > :s"),
                        {"f": facility.id, "r": resident["id"], "s": slot.starts, "e": slot.ends}).scalar_one()
    if mine:
        raise BookingError("Anda sudah ada tempahan pada masa itu / You already have a booking then.")
    check_room(conn, facility, slot)
    status = "requested" if facility.needs_approval else "confirmed"
    booking_id = conn.execute(text(
        "INSERT INTO bookings (facility_id, resident_id, starts_at, ends_at, status) VALUES (:f, :r, :s, :e, :st) "
        "RETURNING id"), {"f": facility.id, "r": resident["id"], "s": slot.starts, "e": slot.ends, "st": status}
    ).scalar_one()
    audit(conn, "resident", resident["id"], f"booking_{status}", f"booking:{booking_id}")
    return booking_id, status


def decide(conn: Connection, booking_id: int, approve: bool, staff_id: int, note: str | None) -> Any:
    """Staff confirm or reject a request. Confirming checks the room again (another booking may have been
    confirmed in the meantime). Returns the booking row for the Telegram message."""
    row = conn.execute(text("SELECT b.*, f.name, f.capacity, f.id AS fid FROM bookings b JOIN facilities f ON "
                            "f.id = b.facility_id WHERE b.id = :b FOR UPDATE OF b, f"), {"b": booking_id}).first()
    if row is None:
        raise BookingError("Booking not found.")
    if row.status != "requested":
        raise BookingError("This booking was already decided or cancelled.")
    if approve:
        facility = conn.execute(text("SELECT * FROM facilities WHERE id = :f"), {"f": row.fid}).first()
        check_room(conn, facility, Slot(row.starts_at, row.ends_at), ignore=booking_id)
    conn.execute(text("UPDATE bookings SET status = :s, decided_by = :u, note = :n WHERE id = :b"),
                 {"s": "confirmed" if approve else "rejected", "u": staff_id, "n": note, "b": booking_id})
    audit(conn, "staff", staff_id, "approve_booking" if approve else "reject_booking", f"booking:{booking_id}")
    return conn.execute(text("SELECT b.*, f.name, r.telegram_chat_id FROM bookings b JOIN facilities f ON "
                             "f.id = b.facility_id JOIN residents r ON r.id = b.resident_id WHERE b.id = :b"),
                        {"b": booking_id}).first()


# ---- Telegram (called from app/bot/handlers.py) ----

def facility_list(conn: Connection) -> str:
    rows = conn.execute(text("SELECT * FROM facilities WHERE active ORDER BY name")).all()
    lines = [f"• {f.code} – {f.name}, {f.opens_at:%H:%M}–{f.closes_at:%H:%M}, {f.slot_minutes} min"
             f"{' (perlu kelulusan / needs approval)' if f.needs_approval else ''}" for f in rows]
    tomorrow = datetime.now(MALAYSIA_TIME).date() + timedelta(days=1)
    example = rows[0] if rows else None
    return MESSAGES["list"].format(lines="\n".join(lines), example=example.code if example else "hall",
                                   day=f"{tomorrow:%d/%m/%Y}", hour=f"{example.opens_at:%H:%M}" if example else "18:00")


def handle_book(conn: Connection, resident: dict[str, Any], message_text: str,
                parse_date: Any, now: datetime | None = None) -> str:
    if message_text.strip().lower().split("@")[0] == "/book":
        return facility_list(conn)
    match = _BOOK.match(message_text.strip())
    if not match:
        return MESSAGES["usage"]
    day = parse_date(match.group(2))
    if day is None:
        return MESSAGES["usage"]
    try:
        booking_id, status = request(conn, resident, match.group(1), day, int(match.group(3)), int(match.group(4)), now)
    except BookingError as error:
        return str(error)
    row = conn.execute(text("SELECT b.starts_at, b.ends_at, f.name FROM bookings b JOIN facilities f ON "
                            "f.id = b.facility_id WHERE b.id = :b"), {"b": booking_id}).first()
    return MESSAGES[status].format(ref=ref(booking_id), name=row.name, when=when_text(row.starts_at, row.ends_at))


def my_bookings(conn: Connection, resident: dict[str, Any]) -> str:
    rows = conn.execute(text(
        "SELECT b.id, b.starts_at, b.ends_at, b.status, f.name FROM bookings b JOIN facilities f ON f.id = b.facility_id "
        "WHERE b.resident_id = :r AND b.ends_at > now() AND b.status IN ('requested', 'confirmed') "
        "ORDER BY b.starts_at LIMIT 10"), {"r": resident["id"]}).all()
    if not rows:
        return MESSAGES["none"]
    labels = {"requested": "menunggu / waiting", "confirmed": "disahkan / confirmed"}
    return "\n".join(f"{ref(r.id)} – {r.name}, {when_text(r.starts_at, r.ends_at)} – {labels[r.status]}" for r in rows)


def cancel(conn: Connection, resident: dict[str, Any], message_text: str) -> str:
    match = _CANCEL.match(message_text.strip())
    if not match:
        return "Format: /cancel BK-000012"
    booking_id = int(match.group(1))
    done = conn.execute(text("UPDATE bookings SET status = 'cancelled' WHERE id = :b AND resident_id = :r "
                             "AND status IN ('requested', 'confirmed') AND ends_at > now() RETURNING id"),
                        {"b": booking_id, "r": resident["id"]}).scalar()
    if done is None:  # someone else's booking gets the same answer as a missing one
        return MESSAGES["not_yours"].format(ref=ref(booking_id))
    audit(conn, "resident", resident["id"], "booking_cancelled", f"booking:{booking_id}")
    return MESSAGES["cancelled"].format(ref=ref(booking_id))
