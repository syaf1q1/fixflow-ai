"""Facility bookings (FR-42, improvement guide item 9).

Residents book through Telegram:
    /book                          the facilities, opening hours and how to book
    /book hall 20/12/2026 18:00    ask for one slot (the slot length is set per facility)
    /bookings                      my coming bookings and their status
    /cancel BK-000012              cancel my own booking
Staff approve or reject requests on the website; the resident is told on Telegram with the booking number.
FR-48: or in plain words, "/book BBQ this Saturday evening for 15 people" – the AI booking assistant
(app/ai/booking_agent.py) finds the free times and makes the request with the same rules below.
Paid facilities: the fee (per slot) and refundable deposit are shown; the resident pays at the office or by transfer and
sends a photo of the receipt with the caption BK-000123; staff mark it paid and, after use, refund or keep the deposit.
A reminder is sent on Telegram the day before a confirmed booking.

Rules (all in code, checked inside one transaction that locks the facility row):
- inside opening hours, on the slot grid, not in the past, at most 60 days ahead;
- not during a maintenance closure;
- a facility holds `capacity` CONFIRMED bookings per slot (1 = exclusive: hall, BBQ). Two residents may ask for the
  same exclusive slot, but only one can be confirmed; after a cancellation the slot is free again (unless closed).
- a facility without approval is confirmed at once when there is room; otherwise it waits for staff.
- at most `max_guests` people and `max_slots` slots in a row (FR-48).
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
             "Tempah / Book: /book <kod/code> DD/MM/YYYY HH:MM\ncontoh / e.g. /book {example} {day} {hour}\n"
             "Atau tulis biasa / Or just say it: /book BBQ Sabtu ini malam, 15 orang"),
    "usage": "Format: /book <kod/code> DD/MM/YYYY HH:MM – taip /book untuk senarai / type /book for the list.",
    "unknown": "Kemudahan tidak dijumpai / Facility not found. Taip /book untuk senarai / type /book for the list.",
    "requested": ("Permohonan {ref} diterima: {name}, {when}. Pejabat akan mengesahkan.\n"
                  "Request {ref} received: {name}, {when}. The office will confirm it."),
    "confirmed": ("Tempahan {ref} disahkan: {name}, {when}.\n"
                  "Booking {ref} confirmed: {name}, {when}. Cancel with /cancel {ref}."),
    "receipt": ("Resit diterima untuk {ref}. Pejabat akan menyemak.\n"
                "Receipt received for {ref}. The office will check it."),
    "receipt_not_needed": "{ref}: tiada bayaran diperlukan / nothing to pay for this booking.",
    "reminder": ("Peringatan: esok anda ada tempahan {ref} – {name}, {when}.\n"
                 "Reminder: tomorrow you have booking {ref} – {name}, {when}. Please follow the facility rules and leave "
                 "the area clean after use. Cannot come? /cancel {ref}"),
    "deposit_refunded": "Deposit RM{deposit} untuk {ref} akan dipulangkan / will be refunded. Terima kasih / Thank you!",
    "deposit_kept": "Deposit RM{deposit} untuk {ref} tidak dipulangkan / was not refunded: {note}",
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


def slot_for(facility: Any, day: date, hour: int, minute: int, now: datetime, slots: int = 1) -> Slot:
    """Checks the time against the facility's hours and slot grid; returns the slot (or `slots` slots in a row)
    or raises BookingError."""
    try:
        start_time = time(hour, minute)
    except ValueError:
        raise BookingError("Masa tidak sah / Not a valid time (HH:MM).") from None
    starts = datetime.combine(day, start_time, MALAYSIA_TIME)
    if slots < 1 or slots > getattr(facility, "max_slots", 1):
        raise BookingError(f"{facility.name}: paling lama / at most {getattr(facility, 'max_slots', 1)} slot.")
    ends = starts + timedelta(minutes=facility.slot_minutes * slots)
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


def resident_property(conn: Connection, resident: dict[str, Any]) -> int:
    """FR-44: a resident books the facilities of their own property."""
    return conn.execute(text("SELECT property_id FROM units WHERE id = :u"), {"u": resident["unit_id"]}).scalar_one()


def _facility(conn: Connection, code: str, property_id: int, lock: bool = False) -> Any:
    return conn.execute(text("SELECT * FROM facilities WHERE lower(code) = lower(:c) AND active AND property_id = :p"
                             + (" FOR UPDATE" if lock else "")), {"c": code, "p": property_id}).first()


def request(conn: Connection, resident: dict[str, Any], code: str, day: date, hour: int, minute: int,
            now: datetime | None = None, slots: int = 1, guests: int | None = None,
            source: str = "command") -> tuple[int, str]:
    """A resident's request. Returns (booking id, status). Locks the facility, so two requests are never both
    confirmed for one exclusive slot."""
    now = now or datetime.now(MALAYSIA_TIME)
    facility = _facility(conn, code, resident_property(conn, resident), lock=True)
    if facility is None:
        raise BookingError(MESSAGES["unknown"])
    slot = slot_for(facility, day, hour, minute, now, slots)
    if guests is not None and (guests < 1 or (facility.max_guests and guests > facility.max_guests)):
        raise BookingError(f"{facility.name}: paling ramai / at most {facility.max_guests} orang / people.")
    mine = conn.execute(text("SELECT count(*) FROM bookings WHERE facility_id = :f AND resident_id = :r "
                             "AND status IN ('requested', 'confirmed') AND starts_at < :e AND ends_at > :s"),
                        {"f": facility.id, "r": resident["id"], "s": slot.starts, "e": slot.ends}).scalar_one()
    if mine:
        raise BookingError("Anda sudah ada tempahan pada masa itu / You already have a booking then.")
    check_room(conn, facility, slot)
    status = "requested" if facility.needs_approval else "confirmed"
    fee = facility.fee_rm * slots
    booking_id = conn.execute(text(
        "INSERT INTO bookings (facility_id, resident_id, starts_at, ends_at, status, guests, fee_rm, deposit_rm, payment, "
        "source) VALUES (:f, :r, :s, :e, :st, :g, :fee, :dep, :pay, :src) RETURNING id"),
        {"f": facility.id, "r": resident["id"], "s": slot.starts, "e": slot.ends, "st": status, "g": guests,
         "fee": fee, "dep": facility.deposit_rm, "pay": "unpaid" if fee + facility.deposit_rm > 0 else "free",
         "src": source}).scalar_one()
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

def facility_list(conn: Connection, property_id: int = 1) -> str:
    rows = conn.execute(text("SELECT * FROM facilities WHERE active AND property_id = :p ORDER BY name"),
                        {"p": property_id}).all()
    lines = [f"• {f.code} – {f.name}, {f.opens_at:%H:%M}–{f.closes_at:%H:%M}, {f.slot_minutes} min"
             f"{' (perlu kelulusan / needs approval)' if f.needs_approval else ''}" for f in rows]
    tomorrow = datetime.now(MALAYSIA_TIME).date() + timedelta(days=1)
    example = rows[0] if rows else None
    return MESSAGES["list"].format(lines="\n".join(lines), example=example.code if example else "hall",
                                   day=f"{tomorrow:%d/%m/%Y}", hour=f"{example.opens_at:%H:%M}" if example else "18:00")


# FR-48: a plain message (no /book) that asks to book. Code decides only whether to ASK the AI assistant; if the AI
# says it is not about booking, the message is handled as a complaint as before. Words in English and Malay.
_BOOKING_WORDS = re.compile(
    r"\b(book|booking|bookings|reserve|reservation|tempah|tempahan|nak\s+guna|mahu\s+guna|sewa)\b"
    r"|\b(is|are)\s+the\s+\w+(\s+\w+)?\s+(free|available)\b"
    r"|\b(kosong|available)\s+(tak|ke|x)\b",
    re.IGNORECASE)


def looks_like_booking(message_text: str) -> bool:
    """'Book bbq this saturday evening for 15 people', 'nak tempah dewan Sabtu', 'is the hall free on Friday?'"""
    return bool(_BOOKING_WORDS.search(message_text))


def is_free_text(message_text: str) -> bool:
    """/book with words that are not the exact format: for the AI booking assistant (FR-48)."""
    stripped = message_text.strip()
    return len(stripped.split(None, 1)) == 2 and not _BOOK.match(stripped)


def handle_book(conn: Connection, resident: dict[str, Any], message_text: str,
                parse_date: Any, now: datetime | None = None) -> str:
    if message_text.strip().lower().split("@")[0] == "/book":
        return facility_list(conn, resident_property(conn, resident))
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
    return booking_reply(conn, booking_id)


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


# ---- FR-48: details, free times, receipts, reminders ----

PAY_TEXT = ("Bayar di pejabat atau pindahan bank, kemudian hantar gambar resit dengan keterangan {ref}.\n"
            "Pay at the office or by bank transfer, then send a photo of the receipt with the caption {ref}.")


def booking_row(conn: Connection, booking_id: int) -> Any:
    return conn.execute(text(
        "SELECT b.*, f.name, p.name AS property, u.unit_no, r.telegram_chat_id FROM bookings b "
        "JOIN facilities f ON f.id = b.facility_id JOIN properties p ON p.id = f.property_id "
        "JOIN residents r ON r.id = b.resident_id JOIN units u ON u.id = r.unit_id WHERE b.id = :b"),
        {"b": booking_id}).first()


def details_text(row: Any) -> str:
    """The booking card (like the instructor's example): every detail the resident needs, in one message."""
    status = {"requested": "Menunggu kelulusan / Waiting for approval", "confirmed": "Disahkan / Confirmed",
              "rejected": "Ditolak / Rejected", "cancelled": "Dibatalkan / Cancelled"}[row.status]
    lines = [f"Booking ID — {ref(row.id)}", f"Property — {row.property}", f"Unit — {row.unit_no}",
             f"Facility — {row.name}", f"When — {when_text(row.starts_at, row.ends_at)}"]
    if row.guests:
        lines.append(f"Guests — {row.guests} people")
    if row.fee_rm or row.deposit_rm:
        lines.append(f"Booking fee — RM{row.fee_rm:.2f}")
        lines.append(f"Refundable deposit — RM{row.deposit_rm:.2f}")
    lines.append(f"Status — {status}")
    return "\n".join(lines)


def booking_reply(conn: Connection, booking_id: int) -> str:
    """The resident's answer after a request: the short message, the card and, when there is something to pay, how."""
    row = booking_row(conn, booking_id)
    head = MESSAGES[row.status].format(ref=ref(row.id), name=row.name, when=when_text(row.starts_at, row.ends_at),
                                       note=row.note or "")
    parts = [head, details_text(row)]
    if row.payment == "unpaid":
        parts.append(PAY_TEXT.format(ref=ref(row.id)))
    return "\n\n".join(parts)


def free_slots(conn: Connection, facility: Any, day: date, now: datetime | None = None) -> list[dict[str, Any]]:
    """Every bookable slot of one day with the room left (confirmed bookings count; closures block). Used by the
    booking assistant, so the AI only ever offers times that the code says are free."""
    now = now or datetime.now(MALAYSIA_TIME)
    out = []
    start = datetime.combine(day, facility.opens_at, MALAYSIA_TIME)
    closes = datetime.combine(day, facility.closes_at, MALAYSIA_TIME)
    while start + timedelta(minutes=facility.slot_minutes) <= closes:
        end = start + timedelta(minutes=facility.slot_minutes)
        if now < start <= now + timedelta(days=MAX_DAYS_AHEAD):
            try:
                check_room(conn, facility, Slot(start, end))
                taken = conn.execute(text(
                    "SELECT count(*) FILTER (WHERE status = 'confirmed'), count(*) FILTER (WHERE status = 'requested') "
                    "FROM bookings WHERE facility_id = :f AND starts_at < :e AND ends_at > :s"),
                    {"f": facility.id, "s": start, "e": end}).one()
                out.append({"start": f"{start:%H:%M}", "end": f"{end:%H:%M}", "room_left": facility.capacity - taken[0],
                            "others_waiting": taken[1]})
            except BookingError:
                pass
        start = end
    return out


def attach_receipt(conn: Connection, resident: dict[str, Any], booking_id: int, photo_name: str) -> str | None:
    """A photo with the caption BK-000123: the payment receipt for the resident's own booking. Returns the reply, or
    None when it is not their booking (the photo is then not kept)."""
    row = conn.execute(text("SELECT id, payment FROM bookings WHERE id = :b AND resident_id = :r FOR UPDATE"),
                       {"b": booking_id, "r": resident["id"]}).first()
    if row is None:
        return None
    if row.payment in ("free", "paid"):
        return MESSAGES["receipt_not_needed"].format(ref=ref(booking_id))
    conn.execute(text("UPDATE bookings SET receipt_path = :p, payment = 'receipt_sent' WHERE id = :b"),
                 {"p": photo_name, "b": booking_id})
    audit(conn, "resident", resident["id"], "booking_receipt", f"booking:{booking_id}")
    return MESSAGES["receipt"].format(ref=ref(booking_id))


def due_reminders(now: datetime | None = None) -> list[tuple[int, str]]:
    """Confirmed bookings starting in the next 24 hours, not reminded yet: marks them and returns (chat, message).
    The caller sends them (app/job_reminders.py), so a failed send never repeats a reminder."""
    from app.db import get_engine  # here, so this module stays importable without a database

    now = now or datetime.now(MALAYSIA_TIME)
    with get_engine().begin() as conn:
        rows = conn.execute(text(
            "UPDATE bookings b SET reminded_at = :n FROM facilities f, residents r WHERE f.id = b.facility_id "
            "AND r.id = b.resident_id AND b.status = 'confirmed' AND b.reminded_at IS NULL AND r.left_at IS NULL "
            "AND b.starts_at > :n AND b.starts_at <= :n + interval '24 hours' "
            "RETURNING b.id, b.starts_at, b.ends_at, f.name, r.telegram_chat_id"), {"n": now}).all()
    return [(r.telegram_chat_id, MESSAGES["reminder"].format(ref=ref(r.id), name=r.name,
                                                             when=when_text(r.starts_at, r.ends_at))) for r in rows]
