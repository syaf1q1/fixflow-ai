"""Staff and admin: facility bookings (FR-42, FR-48). Requests, decisions, payments and deposits, facilities (hours,
fee, deposit, guests), maintenance closures and the monthly CSV report.
The rules are in app/bookings.py; residents use the bot (/book, /bookings, /cancel, or plain words to the assistant)."""

import csv
import io
import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app import booking_sync
from app.audit import audit
from app.ai import translate
from app.bookings import MALAYSIA_TIME, MESSAGES, BookingError, booking_reply, booking_row, decide, ref, when_text
from app.photos import UPLOAD_DIR
from app.bot.telegram_api import send_message
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.properties import access_by, check_property, current_property

logger = logging.getLogger(__name__)
staff_only = require_roles("staff", "admin")
router = APIRouter(prefix="/bookings", tags=["bookings"], dependencies=[  # FR-44: only this login's properties
    Depends(staff_only),
    Depends(access_by("booking_id", "SELECT f.property_id FROM bookings b JOIN facilities f ON f.id = b.facility_id "
                                    "WHERE b.id = :i")),
    Depends(access_by("facility_id", "SELECT property_id FROM facilities WHERE id = :i")),
])


@router.get("")
def list_bookings(status: Literal["requested", "confirmed", "rejected", "cancelled"] | None = None,
                  upcoming: bool = True, conn: Connection = Depends(get_db),
                  user: CurrentUser = Depends(staff_only),
                  property_id: int = Depends(current_property)) -> list[dict[str, Any]]:
    """Requests waiting first, then by time. Residents are shown by unit only."""
    rows = conn.execute(text(
        "SELECT b.id, b.starts_at, b.ends_at, b.status, b.note, b.created_at, f.name AS facility, f.capacity, "
        "b.guests, b.fee_rm, b.deposit_rm, b.payment, b.deposit_status, b.source, b.receipt_path IS NOT NULL AS receipt, "
        "b.request_text, b.request_text_en, b.request_language, b.calendar_status, b.emailed_at, b.sync_error, "
        "u.unit_no FROM bookings b JOIN facilities f ON f.id = b.facility_id JOIN residents r ON r.id = b.resident_id "
        "JOIN units u ON u.id = r.unit_id WHERE f.property_id = :prop AND (CAST(:s AS text) IS NULL OR b.status = :s) "
        "AND (NOT :up OR b.ends_at > now() OR b.deposit_status = 'held') "
        "ORDER BY (b.status = 'requested') DESC, b.starts_at LIMIT 300"),
        {"s": status, "up": upcoming, "prop": property_id}).mappings().all()
    audit(conn, user.role, user.id, "view_bookings", None)
    return [{**dict(r), "ref": ref(r["id"]), "when": when_text(r["starts_at"], r["ends_at"])} for r in rows]


@router.get("/schedule")
def schedule(start: date, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only),
             property_id: int = Depends(current_property)) -> dict[str, list[dict[str, Any]]]:
    """Six calendar weeks, including past entries and closures that began before the first day."""
    if not date(1, 1, 2) <= start <= date.max - timedelta(days=42):
        raise HTTPException(status_code=422, detail="Invalid calendar start date.")
    first = datetime.combine(start, time.min, tzinfo=MALAYSIA_TIME)
    params = {"prop": property_id, "start": first, "end": first + timedelta(days=42)}
    bookings = conn.execute(text(
        "SELECT b.id, b.starts_at, b.ends_at, b.status, f.name AS facility, u.unit_no, "
        "b.guests, b.payment, b.source, b.request_text, b.request_text_en "
        "FROM bookings b JOIN facilities f ON f.id = b.facility_id JOIN residents r ON r.id = b.resident_id "
        "JOIN units u ON u.id = r.unit_id WHERE f.property_id = :prop "
        "AND b.starts_at < :end AND b.ends_at > :start ORDER BY b.starts_at, b.id"), params).mappings()
    closures = conn.execute(text(
        "SELECT c.id, c.starts_at, c.ends_at, c.reason, f.name AS facility FROM facility_closures c "
        "JOIN facilities f ON f.id = c.facility_id WHERE f.property_id = :prop "
        "AND c.starts_at < :end AND c.ends_at > :start ORDER BY c.starts_at, c.id"), params).mappings()
    audit(conn, user.role, user.id, "view_bookings", None)
    return {"bookings": [{**dict(b), "ref": ref(b["id"])} for b in bookings],
            "closures": [dict(c) for c in closures]}


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


@router.get("/calendar")
def calendar_setup(user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """FR-52: whether bookings go to Google Calendar (Composio set up) – shown at the top of the page."""
    return {"composio": booking_sync.composio_ready()}


@router.post("/{booking_id}/calendar")
def sync_now(booking_id: int, user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """FR-52: add a confirmed booking to Google Calendar and email the resident now (or try again after a failure)."""
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE bookings SET sync_attempts = 0, calendar_status = CASE WHEN calendar_status = 'off' "
                          "THEN 'none' ELSE calendar_status END WHERE id = :b"), {"b": booking_id})
        audit(conn, user.role, user.id, "booking_calendar", f"booking:{booking_id}")
    return booking_sync.sync_booking(booking_id)


@router.post("/{booking_id}/decision")
async def decide_booking(booking_id: int, body: DecisionIn, background: BackgroundTasks,
                         user: CurrentUser = Depends(staff_only)) -> dict:
    """Confirm or reject a request; the resident is told on Telegram. A slot that is already full cannot be
    confirmed (409), so an exclusive slot is never confirmed twice."""
    note = (body.note or "").strip() or None
    if not body.approve and not note:
        raise HTTPException(status_code=422, detail="Give the resident a reason.")
    try:
        with get_engine().begin() as conn:
            row = decide(conn, booking_id, body.approve, user.id, note)
    except BookingError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    key = "confirmed" if body.approve else "rejected"
    with get_engine().connect() as conn:  # FR-48: the full card, with the fee, deposit and how to pay
        message = booking_reply(conn, row.id)
        language = conn.execute(text("SELECT r.language FROM bookings b JOIN residents r ON r.id = b.resident_id "
                                     "WHERE b.id = :b"), {"b": row.id}).scalar()
    if language:  # FR-51: also in Mandarin or Tamil
        message = translate.with_translation(message, language)
    background.add_task(booking_sync.sync_booking, row.id)  # FR-52: Google Calendar and email, after answering
    told = False
    try:
        await send_message(row.telegram_chat_id, message)
        told = True
    except httpx.HTTPError as error:
        logger.warning("Booking message for %s not sent: %s", ref(row.id), type(error).__name__)
    return {"ref": ref(row.id), "status": key, "sent_to_resident": told}


@router.get("/facilities")
def facilities(conn: Connection = Depends(get_db), property_id: int = Depends(current_property)) -> list[dict[str, Any]]:
    rows = conn.execute(text("SELECT * FROM facilities WHERE property_id = :p ORDER BY active DESC, name"),
                        {"p": property_id}).mappings().all()
    return [{**dict(r), "opens_at": f"{r['opens_at']:%H:%M}", "closes_at": f"{r['closes_at']:%H:%M}"} for r in rows]


class FacilityIn(BaseModel):
    opens_at: time
    closes_at: time
    slot_minutes: int = Field(ge=30, le=480)
    capacity: int = Field(ge=1, le=200)
    needs_approval: bool
    active: bool
    # FR-48 (left out = unchanged)
    fee_rm: Decimal | None = Field(default=None, ge=0, le=10000)
    deposit_rm: Decimal | None = Field(default=None, ge=0, le=10000)
    max_guests: int | None = Field(default=None, ge=1, le=1000)
    max_slots: int | None = Field(default=None, ge=1, le=12)


@router.post("/facilities/{facility_id}")
def update_facility(facility_id: int, body: FacilityIn, conn: Connection = Depends(get_db),
                    user: CurrentUser = Depends(staff_only)) -> dict:
    """Opening hours, slot length, capacity (1 = exclusive), approval, and on/off for this property."""
    if body.closes_at <= body.opens_at:
        raise HTTPException(status_code=422, detail="Closing time must be after opening time.")
    found = conn.execute(text(
        "UPDATE facilities SET opens_at = :opens_at, closes_at = :closes_at, slot_minutes = :slot_minutes, "
        "capacity = :capacity, needs_approval = :needs_approval, active = :active, "
        "fee_rm = COALESCE(:fee_rm, fee_rm), deposit_rm = COALESCE(:deposit_rm, deposit_rm), "
        "max_guests = COALESCE(:max_guests, max_guests), max_slots = COALESCE(:max_slots, max_slots) "
        "WHERE id = :i RETURNING id"),
        {**body.model_dump(), "i": facility_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Facility not found.")
    audit(conn, user.role, user.id, "update_facility", f"facility:{facility_id}")
    return {"id": facility_id}


class ClosureIn(BaseModel):
    facility_id: int
    starts_at: datetime
    ends_at: datetime
    reason: str = Field(min_length=3, max_length=120)


@router.get("/closures")
def closures(conn: Connection = Depends(get_db), property_id: int = Depends(current_property)) -> list[dict[str, Any]]:
    rows = conn.execute(text("SELECT c.id, c.starts_at, c.ends_at, c.reason, f.name AS facility FROM facility_closures c "
                             "JOIN facilities f ON f.id = c.facility_id WHERE c.ends_at > now() AND f.property_id = :p "
                             "ORDER BY c.starts_at"), {"p": property_id})
    return [{**dict(r), "when": when_text(r["starts_at"], r["ends_at"])} for r in rows.mappings()]


@router.post("/closures")
def add_closure(body: ClosureIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only)) -> dict:
    """Blocks a facility (e.g. pool maintenance). New bookings in that time are refused; confirmed bookings that
    clash are listed so staff can call those residents."""
    if body.ends_at <= body.starts_at:
        raise HTTPException(status_code=422, detail="The end must be after the start.")
    found = conn.execute(text("SELECT property_id FROM facilities WHERE id = :f"), {"f": body.facility_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Facility not found.")
    check_property(conn, user, found)  # FR-44: not another property's facility
    closure_id = conn.execute(text(
        "INSERT INTO facility_closures (facility_id, starts_at, ends_at, reason, created_by) "
        "VALUES (:f, :s, :e, :r, :u) RETURNING id"),
        {"f": body.facility_id, "s": body.starts_at, "e": body.ends_at, "r": body.reason.strip(), "u": user.id}
    ).scalar_one()
    clashes = conn.execute(text(
        "SELECT b.id FROM bookings b WHERE b.facility_id = :f AND b.status = 'confirmed' AND b.starts_at < :e "
        "AND b.ends_at > :s ORDER BY b.starts_at"), {"f": body.facility_id, "s": body.starts_at, "e": body.ends_at}
    ).scalars().all()
    audit(conn, user.role, user.id, "add_facility_closure", f"facility:{body.facility_id}")
    return {"id": closure_id, "clashing_bookings": [ref(i) for i in clashes]}


# ---- FR-48: payments, deposits, receipts and the monthly report ----

class PaymentIn(BaseModel):
    action: Literal["paid", "refund_deposit", "keep_deposit"]
    note: str | None = Field(default=None, max_length=300)


@router.post("/{booking_id}/payment")
async def payment(booking_id: int, body: PaymentIn, user: CurrentUser = Depends(staff_only)) -> dict:
    """Paid: the receipt (or cash at the office) was checked; a deposit is then held. After use: refund the deposit,
    or keep it with a reason (damage, not cleaned). The resident is told on Telegram about the deposit."""
    note = (body.note or "").strip() or None
    with get_engine().begin() as conn:
        row = conn.execute(text("SELECT payment, deposit_status, deposit_rm FROM bookings WHERE id = :b FOR UPDATE"),
                           {"b": booking_id}).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Booking not found.")
        if body.action == "paid":
            if row.payment not in ("unpaid", "receipt_sent"):
                raise HTTPException(status_code=409, detail="Nothing to pay for this booking (or already paid).")
            conn.execute(text("UPDATE bookings SET payment = 'paid', deposit_status = CASE WHEN deposit_rm > 0 "
                              "THEN 'held' ELSE 'none' END WHERE id = :b"), {"b": booking_id})
        else:
            if row.deposit_status != "held":
                raise HTTPException(status_code=409, detail="No deposit is held for this booking.")
            if body.action == "keep_deposit" and not note:
                raise HTTPException(status_code=422, detail="Give the resident a reason.")
            conn.execute(text("UPDATE bookings SET deposit_status = :d, note = COALESCE(:n, note) WHERE id = :b"),
                         {"d": "refunded" if body.action == "refund_deposit" else "kept", "n": note, "b": booking_id})
        audit(conn, user.role, user.id, f"booking_{body.action}", f"booking:{booking_id}")
        full = booking_row(conn, booking_id)
    told = None
    if body.action != "paid":
        key = "deposit_refunded" if body.action == "refund_deposit" else "deposit_kept"
        told = False
        try:
            await send_message(full.telegram_chat_id, MESSAGES[key].format(ref=ref(booking_id), deposit=f"{full.deposit_rm:.2f}",
                                                                          note=note or ""))
            told = True
        except httpx.HTTPError as error:
            logger.warning("Deposit message for %s not sent: %s", ref(booking_id), type(error).__name__)
    return {"ref": ref(booking_id), "payment": full.payment, "deposit_status": full.deposit_status,
            "sent_to_resident": told}


@router.get("/{booking_id}/receipt")
def receipt(booking_id: int, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only)) -> FileResponse:
    """The resident's receipt photo, only behind the staff login."""
    name = conn.execute(text("SELECT receipt_path FROM bookings WHERE id = :b"), {"b": booking_id}).scalar()
    path = UPLOAD_DIR / Path(name or "").name
    if not name or not path.is_file():
        raise HTTPException(status_code=404, detail="No receipt for this booking.")
    audit(conn, user.role, user.id, "view_booking_receipt", f"booking:{booking_id}")
    return FileResponse(path, media_type="image/png" if path.suffix == ".png" else "image/jpeg",
                        headers={"Cache-Control": "private, no-store"})


_REPORT = (
    "SELECT b.id, f.name AS facility, u.unit_no, b.starts_at, b.ends_at, b.guests, b.status, b.fee_rm, b.deposit_rm, "
    "b.payment, b.deposit_status, b.source FROM bookings b JOIN facilities f ON f.id = b.facility_id "
    "JOIN residents r ON r.id = b.resident_id JOIN units u ON u.id = r.unit_id WHERE f.property_id = :p "
    "AND b.starts_at >= :a AND b.starts_at < :z ORDER BY b.starts_at"
)


@router.get("/report.csv")
def monthly_report(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"), conn: Connection = Depends(get_db),
                   user: CurrentUser = Depends(staff_only), property_id: int = Depends(current_property)) -> Response:
    """Every booking of one month (Malaysia time) with fees, deposits and payment – for the JMB's monthly report."""
    first = date.fromisoformat(month + "-01")
    nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    start = datetime.combine(first, time(0), MALAYSIA_TIME)
    end = datetime.combine(nxt, time(0), MALAYSIA_TIME)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Booking", "Facility", "Unit", "Starts", "Ends", "Guests", "Status", "Fee RM", "Deposit RM",
                     "Payment", "Deposit", "Made by"])
    for r in conn.execute(text(_REPORT), {"p": property_id, "a": start, "z": end}):
        writer.writerow([ref(r.id), r.facility, r.unit_no, f"{r.starts_at.astimezone(MALAYSIA_TIME):%Y-%m-%d %H:%M}",
                         f"{r.ends_at.astimezone(MALAYSIA_TIME):%H:%M}", r.guests or "", r.status, r.fee_rm,
                         r.deposit_rm, r.payment, r.deposit_status, "AI assistant" if r.source == "agent" else "command"])
    audit(conn, user.role, user.id, "booking_report", f"month:{month}")
    return Response("\ufeff" + out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="hunione-bookings-{month}.csv"'})
