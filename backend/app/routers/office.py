"""Staff and admin: the responsible staff member and escalation (FR-37), and unit history (FR-38).

Improvement guide items 4 and 11. Every route here is for staff and admins only (checked on the server, NFR-01).
"""

import re
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db, get_engine
from app.deps import CurrentUser, require_roles
from app.escalation import escalate, send_all, send_owner_email, ticket_no
from app.job_emails import send_quietly, staff_address, ticket_page
from app.properties import current_property, ticket_access

staff_only = require_roles("staff", "admin")
router = APIRouter(tags=["office"], dependencies=[Depends(staff_only), Depends(ticket_access)])  # FR-44

FINISHED = ("closed", "rejected", "linked")
_UNIT = re.compile(r"^[A-Z]-\d{2}-\d{2}$")  # A-12-03; landed: street-row-house
REPEAT_DAYS = 90  # the same kind of problem INSIDE one unit twice within 90 days is flagged for staff


# ---- FR-37: responsible staff and escalation ----

@router.get("/office/staff")
def staff_list(conn: Connection = Depends(get_db), property_id: int = Depends(current_property)) -> list[dict[str, Any]]:
    """Who can be made responsible: the management company, and staff and JMB admins of the selected property."""
    rows = conn.execute(text(
        "SELECT id, email, role FROM staff_users s WHERE email_verified "
        "AND (role = 'manager' OR (role IN ('staff', 'admin') AND EXISTS (SELECT 1 FROM property_access a "
        "WHERE a.staff_id = s.id AND a.property_id = :p))) "
        "AND (locked_until IS NULL OR locked_until < now()) ORDER BY role DESC, email"), {"p": property_id}).mappings().all()
    return [dict(r) for r in rows]


class OwnerIn(BaseModel):
    staff_id: int | None = Field(default=None, description="null = nobody is responsible")


def _open_ticket(conn: Connection, complaint_id: int) -> Any:
    row = conn.execute(text("SELECT id, status, owner_id FROM complaints WHERE id = :c FOR UPDATE"),
                       {"c": complaint_id}).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Ticket not found.")
    if row.status in FINISHED:
        raise HTTPException(status_code=409, detail="This ticket is closed.")
    return row


@router.post("/complaints/{complaint_id}/owner")
def set_owner(complaint_id: int, body: OwnerIn, background: BackgroundTasks,
              user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """Makes one staff member responsible for the ticket (or nobody). The new person gets an email.
    Committed before the answer, so the page that reloads right away already sees it."""
    with get_engine().begin() as conn:
        return _set_owner(conn, complaint_id, body, background, user)


def _set_owner(conn: Connection, complaint_id: int, body: OwnerIn, background: BackgroundTasks,
               user: CurrentUser) -> dict[str, Any]:
    _open_ticket(conn, complaint_id)
    email = None
    if body.staff_id is not None:
        email = conn.execute(text(  # FR-44: staff must have access to the ticket's property
            "SELECT s.email FROM staff_users s, complaints c WHERE s.id = :s AND c.id = :c AND s.email_verified "
            "AND (s.role = 'manager' OR (s.role IN ('staff', 'admin') AND EXISTS (SELECT 1 FROM property_access a "
            "WHERE a.staff_id = s.id AND a.property_id = c.property_id)))"),
            {"s": body.staff_id, "c": complaint_id}).scalar()
        if email is None:
            raise HTTPException(status_code=422, detail="Pick a staff or admin account.")
    conn.execute(text("UPDATE complaints SET owner_id = :s WHERE id = :c"), {"s": body.staff_id, "c": complaint_id})
    conn.execute(text("INSERT INTO complaint_events (complaint_id, actor_type, actor_id, event, detail) "
                      "VALUES (:c, 'staff', :u, 'responsible', :d)"),
                 {"c": complaint_id, "u": user.id, "d": email or "Nobody"})
    audit(conn, user.role, user.id, "set_owner", f"complaint:{complaint_id}")
    if body.staff_id is not None and body.staff_id != user.id:
        address = staff_address(conn, body.staff_id)
        if address:
            background.add_task(send_quietly, send_owner_email, address, ticket=ticket_no(complaint_id),
                                by=user.email, link=ticket_page(complaint_id))
    return {"ticket": ticket_no(complaint_id), "owner": email, "emailed": bool(body.staff_id and body.staff_id != user.id)}


class EscalateIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/complaints/{complaint_id}/escalate")
def escalate_ticket(complaint_id: int, body: EscalateIn, background: BackgroundTasks,
                    user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """Staff escalate by hand: the managers (admins) get an email; the reason goes in the timeline."""
    with get_engine().begin() as conn:  # committed before the answer (the page reloads right away)
        _open_ticket(conn, complaint_id)
        emails = escalate(conn, complaint_id, body.reason.strip(), user.role, user.id)
    background.add_task(send_all, emails)
    return {"ticket": ticket_no(complaint_id), "managers_told": len(emails)}


# ---- FR-38: unit history ----

def _where(location: str | None) -> str:
    return {"own_unit": "Inside the unit", "common_area": "Common area (reported from this unit)"}.get(
        location or "", "Not sorted")


def _responsibility(location: str | None, company: str | None) -> str:
    if location == "own_unit":
        return "Owner (the owner's own contractor, Rule 7.1)"
    if company:
        return f"JMB – {company}"
    return "JMB office" if location == "common_area" else "Not decided yet"


@router.get("/units/{unit_no}/history")
def unit_history(unit_no: str, conn: Connection = Depends(get_db), user: CurrentUser = Depends(staff_only),
                 property_id: int = Depends(current_property)) -> dict[str, Any]:
    """Every ticket reported from this unit (by any resident who lived there, or logged by staff), newest first.
    Joined reports point to their main building ticket. No names, Telegram ids or message text of past residents:
    only the facts of each case."""
    unit = unit_no.strip().upper()
    if not _UNIT.match(unit):
        raise HTTPException(status_code=422, detail="Use a unit like A-12-03.")
    found = conn.execute(text("SELECT id, block FROM units WHERE unit_no = :u AND property_id = :p"),
                         {"u": unit, "p": property_id}).first()  # FR-44: this property's unit
    if found is None:
        raise HTTPException(status_code=404, detail="Unit not found.")
    rows = conn.execute(text(
        "SELECT c.id, c.created_at, c.closed_at, c.status, c.complaint_type, c.location, c.urgency, c.same_as, "
        "c.reopened_count, c.feedback, c.job_note, m.status AS main_status, "
        "(SELECT cc.name FROM jobs j JOIN contractor_companies cc ON cc.id = j.company_id "
        " WHERE j.complaint_id = COALESCE(c.same_as, c.id) ORDER BY j.id DESC LIMIT 1) AS company, "
        "(SELECT j.contractor_note FROM jobs j WHERE j.complaint_id = COALESCE(c.same_as, c.id) "
        " AND j.contractor_note IS NOT NULL ORDER BY j.id DESC LIMIT 1) AS repair_note "
        "FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
        "LEFT JOIN complaints m ON m.id = c.same_as "
        "WHERE COALESCE(r.unit_id, c.unit_id) = :u ORDER BY c.created_at DESC, c.id DESC LIMIT 200"),
        {"u": found.id}).mappings().all()
    # Repeated problem: the same type INSIDE the unit at least twice within REPEAT_DAYS (a recurring fault).
    # Common-area reports from one unit are usually different places (another light, the lift), so not counted.
    inside = [r for r in rows if r["location"] == "own_unit"]
    repeated: set[int] = set()
    for i, a in enumerate(inside):
        for b in inside[i + 1:]:
            if (a["complaint_type"] and a["complaint_type"] == b["complaint_type"]
                    and abs((a["created_at"] - b["created_at"]).days) <= REPEAT_DAYS):
                repeated |= {a["id"], b["id"]}
    audit(conn, user.role, user.id, "view_unit_history", f"unit:{unit}")
    return {
        "unit": unit,
        "block": found.block,
        "tickets": [
            {
                "id": r["id"],
                "ticket": ticket_no(r["id"]),
                "reported_at": r["created_at"],
                "closed_at": r["closed_at"],
                "type": r["complaint_type"],
                "urgency": r["urgency"],
                "where": _where(r["location"]),
                "responsibility": _responsibility(r["location"], r["company"]),
                "status": r["main_status"] if r["same_as"] else r["status"],
                "main_ticket": {"id": r["same_as"], "ticket": ticket_no(r["same_as"])} if r["same_as"] else None,
                "repair_note": r["repair_note"],
                "reopened": r["reopened_count"],
                "feedback": r["feedback"],
                "repeated": r["id"] in repeated,
            }
            for r in rows
        ],
    }
