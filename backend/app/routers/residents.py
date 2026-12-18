"""Residents of the current property (FR-47): add, resend the email link, move out; and the public confirm page.
Logic: app/residents.py. Staff and JMB admins of the property (the management company too)."""

import smtplib
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app import booking_sync, residents
from app.audit import audit
from app.config import load_settings
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.mailer import MailSettingsError
from app.properties import current_property

office = require_roles("staff", "admin")


def jmb_admin(user: CurrentUser = Depends(require_roles("admin"))) -> CurrentUser:
    """Adding, re-inviting and moving out residents: only the property's own JMB admin. The management company and
    JMB staff can see the list but not change it."""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Only the JMB admin of this property adds or moves out residents.")
    return user
router = APIRouter(prefix="/residents", tags=["residents"])

_LIST = residents.PROFILE_SQL + (
    " WHERE u.property_id = :p ORDER BY (r.moved_out_at IS NOT NULL), u.unit_no, r.full_name LIMIT 2000")
_OLD = ("SELECT count(*) FROM residents x JOIN units u ON u.id = x.unit_id WHERE u.property_id = :p AND x.left_at IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM resident_profiles r WHERE r.resident_id = x.id)")


def _status(row: dict[str, Any]) -> str:
    if row["moved_out_at"]:
        return "moved_out"
    if row["resident_id"]:
        return "connected"
    return "confirmed" if row["email_verified_at"] else "email_sent"


def _row(row: dict[str, Any]) -> dict[str, Any]:
    return {"id": row["id"], "unit_no": row["unit_no"], "full_name": row["full_name"], "email": row["email"],
            "phone": "+" + row["phone"], "occupant": row["occupant"], "status": _status(row),
            "created_at": row["created_at"]}


@router.get("")
def list_residents(conn: Connection = Depends(get_db), user: CurrentUser = Depends(office),
                   property_id: int = Depends(current_property)) -> dict[str, Any]:
    rows = conn.execute(text(_LIST), {"p": property_id}).mappings().all()
    audit(conn, user.role, user.id, "view_residents", f"property:{property_id}")
    return {"items": [_row(dict(r)) for r in rows],
            "code_only": conn.execute(text(_OLD), {"p": property_id}).scalar(),
            "bot_link": _bot_link()}


def _bot_link() -> str | None:
    name = load_settings().telegram_bot_username
    return f"https://t.me/{name}" if name else None


class ResidentIn(BaseModel):
    unit_no: str = Field(min_length=3, max_length=20)
    full_name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=6, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
    phone: str = Field(min_length=9, max_length=25)
    occupant: Literal["owner", "tenant"] = "owner"


def _send(conn: Connection, profile_id: int) -> bool:
    found = residents.profile(conn, profile_id)
    link = residents.new_link(conn, profile_id)
    try:
        return residents.send_invite(found, link)
    except (OSError, smtplib.SMTPException, MailSettingsError) as error:
        raise HTTPException(status_code=502, detail="Could not send the email. Check the mail settings.") from error


@router.post("", status_code=201)
def add_resident(body: ResidentIn, user: CurrentUser = Depends(jmb_admin),
                 property_id: int = Depends(current_property)) -> dict[str, Any]:
    phone = residents.normalise_phone(body.phone)
    if phone is None:
        raise HTTPException(status_code=422, detail="Enter the phone number with its country code or starting with 0.")
    with get_engine().begin() as conn:  # saved before the answer, so the list reloads with it
        unit_id = conn.execute(text("SELECT id FROM units WHERE property_id = :p AND unit_no = :u"),
                               {"p": property_id, "u": body.unit_no.strip().upper()}).scalar()
        if unit_id is None:
            raise HTTPException(status_code=422, detail="No such unit in this property.")
        if conn.execute(text("SELECT 1 FROM resident_profiles WHERE phone = :ph AND moved_out_at IS NULL"),
                        {"ph": phone}).scalar():
            raise HTTPException(status_code=409, detail="A resident with this phone number is already registered.")
        profile_id = conn.execute(text(
            "INSERT INTO resident_profiles (unit_id, full_name, email, phone, occupant, created_by) "
            "VALUES (:u, :n, :e, :ph, :o, :by) RETURNING id"),
            {"u": unit_id, "n": body.full_name.strip(), "e": body.email.strip().lower(), "ph": phone,
             "o": body.occupant, "by": user.id}).scalar_one()
        emailed = _send(conn, profile_id)
        audit(conn, user.role, user.id, "add_resident", f"resident_profile:{profile_id}")
        row = _row(residents.profile(conn, profile_id))
    return {**row, "emailed": emailed}


def _mine(conn: Connection, profile_id: int, property_id: int) -> dict[str, Any]:
    found = residents.profile(conn, profile_id)
    if found is None or found["property_id"] != property_id:
        raise HTTPException(status_code=404, detail="Resident not found.")
    return found


@router.post("/{profile_id}/resend")
def resend(profile_id: int, user: CurrentUser = Depends(jmb_admin),
           property_id: int = Depends(current_property)) -> dict[str, bool]:
    with get_engine().begin() as conn:
        found = _mine(conn, profile_id, property_id)
        if found["moved_out_at"] or found["email_verified_at"]:
            raise HTTPException(status_code=409, detail="Already confirmed (or moved out).")
        emailed = _send(conn, profile_id)
        audit(conn, user.role, user.id, "resend_resident_link", f"resident_profile:{profile_id}")
    return {"emailed": emailed}


@router.post("/{profile_id}/move-out")
def move_out(profile_id: int, background: BackgroundTasks, user: CurrentUser = Depends(jmb_admin),
             property_id: int = Depends(current_property)) -> dict[str, Any]:
    with get_engine().begin() as conn:
        found = _mine(conn, profile_id, property_id)
        if found["moved_out_at"]:
            raise HTTPException(status_code=409, detail="Already moved out.")
        residents.move_out(conn, profile_id)
        audit(conn, user.role, user.id, "resident_moved_out", f"resident_profile:{profile_id}")
    if found.get("resident_id"):  # FR-52: their cancelled bookings leave Google Calendar
        background.add_task(booking_sync.sync_resident, found["resident_id"])
    return {"id": profile_id, "status": "moved_out"}


# ---- the resident's own page, opened from the email (no login: the token is the key) ----

class TokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=100)


@router.post("/verify/details")
def verify_details(body: TokenIn, conn: Connection = Depends(get_db)) -> dict[str, Any]:
    """What the email page shows. POST, so the token never appears in server logs as a query string."""
    found = residents.by_token(conn, body.token)
    if found is None:
        raise HTTPException(status_code=404, detail="This link has expired or was replaced. Ask the management office.")
    return {"full_name": found["full_name"], "unit_no": found["unit_no"], "property": found["property"],
            "phone": residents.masked(found["phone"]), "occupant": found["occupant"],
            "confirmed": found["email_verified_at"] is not None, "bot_link": _bot_link()}


@router.post("/verify")
def verify(body: TokenIn) -> dict[str, Any]:
    with get_engine().begin() as conn:
        found = residents.by_token(conn, body.token)
        if found is None:
            raise HTTPException(status_code=404, detail="This link has expired or was replaced. Ask the management office.")
        conn.execute(text("UPDATE resident_profiles SET email_verified_at = COALESCE(email_verified_at, now()) "
                          "WHERE id = :i"), {"i": found["id"]})
        audit(conn, "resident", None, "resident_email_confirmed", f"resident_profile:{found['id']}")
    return {"confirmed": True, "bot_link": _bot_link()}
