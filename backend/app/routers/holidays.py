"""FR-56: branch office holidays (rules in app/holidays.py).

- GET /holidays: inside a property, that property's holidays; HQ on its all-properties overview, every property's.
- POST /holidays: a JMB admin for their own property, or HQ for any property. No HQ approval: HQ is notified, and the
  residents get a Telegram announcement (unless "notify residents" is off).
- POST /holidays/{id}/cancel: withdraws a holiday that has not ended; residents who were told get a short update.
Staff can see the holidays; only admins and HQ set them."""

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app import holidays, notifications
from app.audit import audit
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.properties import allowed_properties, check_property, optional_property
from app.resident_info import DEFAULT_GUARDHOUSE
from app.routers import announcements

viewers = require_roles("staff", "admin")
setters = require_roles("admin")  # and the manager (HQ), see app/deps.require_roles
router = APIRouter(prefix="/holidays", tags=["holidays"])
MAX_DAYS = 31
_LIST = ("SELECT h.id, h.property_id, p.name AS property, h.title, h.starts_on, h.ends_on, h.reopens_on, "
         "h.emergency_phone, h.notify_residents, h.created_at, h.cancelled_at, s.email AS by FROM property_holidays h "
         "JOIN properties p ON p.id = h.property_id LEFT JOIN staff_users s ON s.id = h.created_by "
         "WHERE h.property_id = ANY(:props) ORDER BY (h.cancelled_at IS NULL AND h.ends_on >= :d) DESC, "
         "CASE WHEN h.ends_on >= :d THEN h.starts_on END, h.starts_on DESC LIMIT 200")


def state(row: dict[str, Any], day: date) -> str:
    if row["cancelled_at"]:
        return "cancelled"
    if row["ends_on"] < day:
        return "finished"
    return "closed" if row["starts_on"] <= day else "upcoming"


@router.get("")
def list_holidays(conn: Connection = Depends(get_db), user: CurrentUser = Depends(viewers),
                  property_id: int | None = Depends(optional_property)) -> dict[str, Any]:
    props = [property_id] if property_id else allowed_properties(conn, user)
    day = holidays.today()
    rows = [dict(r) for r in conn.execute(text(_LIST), {"props": props, "d": day}).mappings()]
    for r in rows:
        r["state"] = state(r, day)
    names = conn.execute(text("SELECT id, name FROM properties WHERE id = ANY(:p) ORDER BY id"), {"p": props}).mappings()
    return {"items": rows, "properties": [dict(n) for n in names], "today": day,
            "can_edit": user.role in ("admin", "manager")}


class HolidayIn(BaseModel):
    property_id: int | None = Field(default=None, description="HQ chooses the property; a JMB admin's is their own")
    title: str = Field(min_length=3, max_length=80)
    starts_on: date
    ends_on: date
    reopens_on: date | None = Field(default=None, description="Empty: the day after the holiday ends")
    emergency_phone: str | None = Field(default=None, max_length=30)
    notify_residents: bool = True


@router.post("", status_code=201)
def add_holiday(body: HolidayIn, background: BackgroundTasks, conn: Connection = Depends(get_db),
                user: CurrentUser = Depends(setters),
                chosen: int | None = Depends(optional_property)) -> dict[str, Any]:
    property_id = chosen if user.role != "manager" or body.property_id is None else body.property_id
    if property_id is None:
        raise HTTPException(status_code=422, detail="Choose the property whose office is closed.")
    check_property(conn, user, property_id)
    reopens = body.reopens_on or body.ends_on + timedelta(days=1)
    if body.ends_on < body.starts_on:
        raise HTTPException(status_code=422, detail="The holiday cannot end before it starts.")
    if body.ends_on < holidays.today():
        raise HTTPException(status_code=422, detail="This holiday has already ended.")
    if (body.ends_on - body.starts_on).days >= MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"A holiday can be at most {MAX_DAYS} days.")
    if reopens <= body.ends_on:
        raise HTTPException(status_code=422, detail="The office must reopen after the holiday ends.")
    clash = conn.execute(text("SELECT title FROM property_holidays WHERE property_id = :p AND cancelled_at IS NULL "
                              "AND starts_on <= :e AND ends_on >= :s"),
                         {"p": property_id, "s": body.starts_on, "e": body.ends_on}).scalar()
    if clash:
        raise HTTPException(status_code=409, detail=f"These days overlap “{clash}”. Cancel that holiday first.")
    prop = conn.execute(text("SELECT name, guardhouse_phone FROM properties WHERE id = :p"), {"p": property_id}).one()
    phone = (body.emergency_phone or "").strip() or prop.guardhouse_phone or DEFAULT_GUARDHOUSE
    title = body.title.strip()
    message = None
    # Its own transaction, committed before the Telegram notice goes out (the notice then saves how many got it).
    with get_engine().begin() as conn:
        holiday_id = conn.execute(text(
            "INSERT INTO property_holidays (property_id, title, starts_on, ends_on, reopens_on, emergency_phone, "
            "notify_residents, created_by) VALUES (:p, :t, :s, :e, :r, :ph, :n, :u) RETURNING id"),
            {"p": property_id, "t": title, "s": body.starts_on, "e": body.ends_on, "r": reopens, "ph": phone,
             "n": body.notify_residents, "u": user.id}).scalar_one()
        by = f"{prop.name} JMB admin" if user.role == "admin" else "HQ management"
        notifications.add(conn, property_id, "holiday", f"{prop.name}: office closed – {title}",
                          holidays.hq_notice(prop.name, title, body.starts_on, body.ends_on, reopens, by), "/holidays")
        audit(conn, user.role, user.id, "add_holiday", f"holiday:{holiday_id}")
        if body.notify_residents:
            announcement_id, message = announcements.save(
                conn, property_id, f"Office closure – {title}",
                holidays.resident_notice(prop.name, title, body.starts_on, body.ends_on, reopens, phone), "holiday", user.id)
    if message is not None:
        background.add_task(announcements.deliver, announcement_id, property_id, message)
    return {"id": holiday_id, "property": prop.name, "reopens_on": reopens, "residents_told": body.notify_residents}


@router.post("/{holiday_id}/cancel")
def cancel_holiday(holiday_id: int, background: BackgroundTasks, user: CurrentUser = Depends(setters)) -> dict[str, Any]:
    with get_engine().begin() as conn:
        message = _cancel(conn, holiday_id, user)
    if message is not None:
        background.add_task(announcements.deliver, *message)
    return {"id": holiday_id, "cancelled": True}


def _cancel(conn: Connection, holiday_id: int, user: CurrentUser) -> tuple[int, int, str] | None:
    row = conn.execute(text("SELECT h.property_id, h.title, h.ends_on, h.cancelled_at, h.notify_residents, p.name "
                            "FROM property_holidays h JOIN properties p ON p.id = h.property_id WHERE h.id = :i"),
                       {"i": holiday_id}).mappings().one_or_none()
    check_property(conn, user, row["property_id"] if row else None)
    if row["cancelled_at"] or row["ends_on"] < holidays.today():
        raise HTTPException(status_code=409, detail="This holiday is already cancelled or over.")
    conn.execute(text("UPDATE property_holidays SET cancelled_at = now() WHERE id = :i"), {"i": holiday_id})
    notifications.add(conn, row["property_id"], "holiday", f"{row['name']}: holiday cancelled – {row['title']}",
                      "The management office keeps its normal hours.", "/holidays")
    audit(conn, user.role, user.id, "cancel_holiday", f"holiday:{holiday_id}")
    if row["notify_residents"]:
        announcement_id, message = announcements.save(
            conn, row["property_id"], f"Office open as usual – {row['title']} cancelled",
            "Pejabat pengurusan dibuka seperti biasa.\nThe management office is open as usual.", "holiday", user.id)
        return announcement_id, row["property_id"], message
    return None
