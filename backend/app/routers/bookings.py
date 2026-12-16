"""Staff and admin: facility bookings (FR-42). Requests, decisions, facilities and maintenance closures.
The rules are in app/bookings.py; residents use the bot (/book, /bookings, /cancel)."""

import logging
from datetime import datetime, time
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.audit import audit
from app.bookings import MESSAGES, BookingError, decide, ref, when_text
from app.bot.telegram_api import send_message
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles

logger = logging.getLogger(__name__)
staff_only = require_roles("staff", "admin")
router = APIRouter(prefix="/bookings", tags=["bookings"], dependencies=[Depends(staff_only)])


@router.get("")
def list_bookings(status: Literal["requested", "confirmed", "rejected", "cancelled"] | None = None,
                  upcoming: bool = True, conn: Connection = Depends(get_db),
                  user: CurrentUser = Depends(staff_only)) -> list[dict[str, Any]]:
    """Requests waiting first, then by time. Residents are shown by unit only."""
    rows = conn.execute(text(
        "SELECT b.id, b.starts_at, b.ends_at, b.status, b.note, b.created_at, f.name AS facility, f.capacity, "
        "u.unit_no FROM bookings b JOIN facilities f ON f.id = b.facility_id JOIN residents r ON r.id = b.resident_id "
        "JOIN units u ON u.id = r.unit_id WHERE (CAST(:s AS text) IS NULL OR b.status = :s) "
        "AND (NOT :up OR b.ends_at > now()) ORDER BY (b.status = 'requested') DESC, b.starts_at LIMIT 300"),
        {"s": status, "up": upcoming}).mappings().all()
    audit(conn, user.role, user.id, "view_bookings", None)
    return [{**dict(r), "ref": ref(r["id"]), "when": when_text(r["starts_at"], r["ends_at"])} for r in rows]


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


@router.post("/{booking_id}/decision")
async def decide_booking(booking_id: int, body: DecisionIn, user: CurrentUser = Depends(staff_only)) -> dict:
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
    message = MESSAGES[key].format(ref=ref(row.id), name=row.name, when=when_text(row.starts_at, row.ends_at),
                                   note=note or "")
    told = False
    try:
        await send_message(row.telegram_chat_id, message)
        told = True
    except httpx.HTTPError as error:
        logger.warning("Booking message for %s not sent: %s", ref(row.id), type(error).__name__)
    return {"ref": ref(row.id), "status": key, "sent_to_resident": told}


@router.get("/facilities")
def facilities(conn: Connection = Depends(get_db)) -> list[dict[str, Any]]:
    rows = conn.execute(text("SELECT * FROM facilities ORDER BY active DESC, name")).mappings().all()
    return [{**dict(r), "opens_at": f"{r['opens_at']:%H:%M}", "closes_at": f"{r['closes_at']:%H:%M}"} for r in rows]


class FacilityIn(BaseModel):
    opens_at: time
    closes_at: time
    slot_minutes: int = Field(ge=30, le=480)
    capacity: int = Field(ge=1, le=200)
    needs_approval: bool
    active: bool


@router.post("/facilities/{facility_id}")
def update_facility(facility_id: int, body: FacilityIn, conn: Connection = Depends(get_db),
                    user: CurrentUser = Depends(staff_only)) -> dict:
    """Opening hours, slot length, capacity (1 = exclusive), approval, and on/off for this property."""
    if body.closes_at <= body.opens_at:
        raise HTTPException(status_code=422, detail="Closing time must be after opening time.")
    found = conn.execute(text(
        "UPDATE facilities SET opens_at = :opens_at, closes_at = :closes_at, slot_minutes = :slot_minutes, "
        "capacity = :capacity, needs_approval = :needs_approval, active = :active WHERE id = :i RETURNING id"),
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
def closures(conn: Connection = Depends(get_db)) -> list[dict[str, Any]]:
    rows = conn.execute(text("SELECT c.id, c.starts_at, c.ends_at, c.reason, f.name AS facility FROM facility_closures c "
                             "JOIN facilities f ON f.id = c.facility_id WHERE c.ends_at > now() ORDER BY c.starts_at"))
    return [{**dict(r), "when": when_text(r["starts_at"], r["ends_at"])} for r in rows.mappings()]


@router.post("/closures")
def add_closure(body: ClosureIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only)) -> dict:
    """Blocks a facility (e.g. pool maintenance). New bookings in that time are refused; confirmed bookings that
    clash are listed so staff can call those residents."""
    if body.ends_at <= body.starts_at:
        raise HTTPException(status_code=422, detail="The end must be after the start.")
    if not conn.execute(text("SELECT 1 FROM facilities WHERE id = :f"), {"f": body.facility_id}).scalar():
        raise HTTPException(status_code=404, detail="Facility not found.")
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
