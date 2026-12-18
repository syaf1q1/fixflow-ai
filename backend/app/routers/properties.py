"""Properties (FR-44, FR-45): the switcher for everyone, and the management company's property management.
Access rules: app/properties.py."""

import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app import catalogue
from app.audit import audit
from app.db import get_engine
from app.property_lifecycle import delete_property, export_zip, remove_photos
from app.config import load_settings
from app.db import get_db
from app.deps import CurrentUser, require_roles
from app.malaysia import POSTCODE, State
from app.properties import (allowed_properties, clear_property_cookie, optional_property, property_info,
                            set_property_cookie)

staff_only = require_roles("staff", "admin")
manager_only = require_roles("manager")  # FR-45: only the management company runs the properties
router = APIRouter(prefix="/properties", tags=["properties"])

CODE = re.compile(r"^[A-Z0-9-]{3,20}$")


@router.get("/mine")
def my_properties(request: Request, conn: Connection = Depends(get_db),
                  user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    """The properties this login may open, and the one selected now (for the switcher and the banner)."""
    allowed = allowed_properties(conn, user)
    if not allowed:
        raise HTTPException(status_code=403, detail="Your account has no property yet. Ask an admin for access.")
    current = optional_property(request, conn, user)  # None: the management company's all-properties overview
    return {"current": property_info(conn, current) if current else None,
            "properties": [property_info(conn, p) for p in allowed]}


class SelectIn(BaseModel):
    property_id: int


@router.post("/select")
def select_property(body: SelectIn, response: Response, conn: Connection = Depends(get_db),
                    user: CurrentUser = Depends(staff_only)) -> dict[str, Any]:
    if body.property_id not in allowed_properties(conn, user):
        raise HTTPException(status_code=404, detail="Not found.")
    set_property_cookie(response, body.property_id, load_settings().cookie_secure)
    audit(conn, user.role, user.id, "select_property", f"property:{body.property_id}")
    return property_info(conn, body.property_id)


@router.post("/clear")
def back_to_portfolio(response: Response, user: CurrentUser = Depends(manager_only)) -> dict[str, bool]:
    """FR-55: the management company leaves the property it opened and goes back to the all-properties overview."""
    clear_property_cookie(response)
    return {"cleared": True}


# ---- admin: the management overview ----

@router.get("")
def overview(conn: Connection = Depends(get_db), user: CurrentUser = Depends(manager_only)) -> list[dict[str, Any]]:
    """Every property (archived ones last) with its units, open tickets, overdue jobs and staff."""
    rows = conn.execute(text(
        "SELECT p.id, p.code, p.name, p.kind, p.address, p.active, p.archived_at, p.exported_at, p.guardhouse_phone, "
        "p.latitude::float AS latitude, p.longitude::float AS longitude, p.state, p.city, p.postcode, "
        "p.office_phone, p.office_email, p.office_hours, "
        "(SELECT count(*) FROM units u WHERE u.property_id = p.id) AS units, "
        "(SELECT count(DISTINCT u.block) FROM units u WHERE u.property_id = p.id) AS blocks, "
        "(SELECT count(*) FROM complaints c WHERE c.property_id = p.id "
        " AND c.status NOT IN ('auto_replied', 'closed', 'rejected', 'linked')) AS open_tickets, "
        "(SELECT count(*) FROM complaints c WHERE c.property_id = p.id AND c.escalated_at IS NOT NULL "
        " AND c.status NOT IN ('auto_replied', 'closed', 'rejected', 'linked')) AS escalated, "
        "(SELECT count(*) FROM property_access a WHERE a.property_id = p.id) AS staff "
        "FROM properties p ORDER BY (p.archived_at IS NOT NULL), p.name")).mappings().all()
    audit(conn, user.role, user.id, "view_properties", None)
    return [dict(r) for r in rows]


class PropertyIn(BaseModel):
    code: str = Field(min_length=3, max_length=20)
    name: str = Field(min_length=3, max_length=80)
    kind: Literal["condominium", "serviced_apartment", "apartment", "semi_d", "terrace"] = "condominium"
    address: str | None = Field(default=None, max_length=200)
    latitude: float | None = Field(default=None, ge=-90, le=90)  # FR-55: the map marker
    longitude: float | None = Field(default=None, ge=-180, le=180)
    state: State  # FR-58: compulsory for new properties (the HQ map groups by state)
    city: str | None = Field(default=None, max_length=80)
    postcode: str | None = Field(default=None, pattern=POSTCODE)


@router.post("")
def add_property(body: PropertyIn, conn: Connection = Depends(get_db), user: CurrentUser = Depends(manager_only)) -> dict:
    code = body.code.strip().upper()
    if not CODE.match(code):
        raise HTTPException(status_code=422, detail="Use 3–20 capital letters, digits or dashes for the code.")
    if conn.execute(text("SELECT 1 FROM properties WHERE code = :c"), {"c": code}).scalar():
        raise HTTPException(status_code=409, detail="That code is already used.")
    property_id = conn.execute(text(
        "INSERT INTO properties (code, name, kind, address, latitude, longitude, state, city, postcode) "
        "VALUES (:c, :n, :k, :a, :la, :lo, :st, :ci, :pc) RETURNING id"),
        {"c": code, "n": body.name.strip(), "k": body.kind, "a": (body.address or "").strip() or None,
         "la": body.latitude, "lo": body.longitude, "st": body.state, "ci": (body.city or "").strip() or None,
         "pc": body.postcode or None}).scalar_one()
    conn.execute(text("INSERT INTO fee_settings (property_id) VALUES (:p)"), {"p": property_id})  # own fee rules
    audit(conn, user.role, user.id, "add_property", f"property:{property_id}")
    return property_info(conn, property_id)


class PropertyEditIn(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    kind: Literal["condominium", "serviced_apartment", "apartment", "semi_d", "terrace"]
    address: str | None = Field(default=None, max_length=200)
    active: bool
    # FR-49: what residents get with /contact (left out = unchanged)
    guardhouse_phone: str | None = Field(default=None, max_length=30)
    office_phone: str | None = Field(default=None, max_length=30)
    office_email: str | None = Field(default=None, max_length=255)
    office_hours: str | None = Field(default=None, max_length=120)
    latitude: float | None = Field(default=None, ge=-90, le=90)  # FR-55 (left out = unchanged)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    state: State | None = None  # FR-58 (left out = unchanged)
    city: str | None = Field(default=None, max_length=80)
    postcode: str | None = Field(default=None, pattern=POSTCODE)


@router.post("/{property_id}")
def edit_property(property_id: int, body: PropertyEditIn, conn: Connection = Depends(get_db),
                  user: CurrentUser = Depends(manager_only)) -> dict:
    contact: dict = {}
    for key in ("guardhouse_phone", "office_phone", "office_email", "office_hours"):
        contact[key] = (getattr(body, key) or "").strip() or None  # an empty box clears it
        contact["set_" + key] = key in body.model_fields_set  # left out of the request = unchanged
    for key in ("latitude", "longitude", "state", "city", "postcode"):
        value = getattr(body, key)
        contact[key] = (value.strip() or None) if isinstance(value, str) else value
        contact["set_" + key] = key in body.model_fields_set
    if contact["set_state"] and contact["state"] is None:
        raise HTTPException(status_code=422, detail="Choose the property's state.")
    found = conn.execute(text("UPDATE properties SET name = :n, kind = :k, address = :a, active = :act, "
                              "guardhouse_phone = CASE WHEN :set_guardhouse_phone THEN :guardhouse_phone ELSE guardhouse_phone END, "
                              "office_phone = CASE WHEN :set_office_phone THEN :office_phone ELSE office_phone END, "
                              "office_email = CASE WHEN :set_office_email THEN :office_email ELSE office_email END, "
                              "office_hours = CASE WHEN :set_office_hours THEN :office_hours ELSE office_hours END, "
                              "latitude = CASE WHEN :set_latitude THEN :latitude ELSE latitude END, "
                              "longitude = CASE WHEN :set_longitude THEN :longitude ELSE longitude END, "
                              "state = CASE WHEN :set_state THEN :state ELSE state END, "
                              "city = CASE WHEN :set_city THEN :city ELSE city END, "
                              "postcode = CASE WHEN :set_postcode THEN :postcode ELSE postcode END "
                              "WHERE id = :p AND archived_at IS NULL RETURNING id"),
                         {"n": body.name.strip(), "k": body.kind, "a": (body.address or "").strip() or None,
                          "act": body.active, "p": property_id, **contact}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Property not found (or archived).")
    audit(conn, user.role, user.id, "edit_property", f"property:{property_id}")
    return property_info(conn, property_id)


@router.post("/{property_id}/archive")
def archive_property(property_id: int, conn: Connection = Depends(get_db),
                     user: CurrentUser = Depends(manager_only)) -> dict:
    """The property left our management: every record is kept, but nobody can switch to it any more."""
    if property_id == 1 and conn.execute(text("SELECT count(*) FROM properties WHERE archived_at IS NULL")).scalar() <= 1:
        raise HTTPException(status_code=409, detail="Keep at least one property.")
    found = conn.execute(text("UPDATE properties SET archived_at = now(), active = false WHERE id = :p "
                              "AND archived_at IS NULL RETURNING id"), {"p": property_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Property not found (or already archived).")
    audit(conn, user.role, user.id, "archive_property", f"property:{property_id}")
    return {"id": property_id, "archived": True}


class UnitsIn(BaseModel):
    blocks: list[str] = Field(min_length=1, max_length=10)
    floors: int = Field(ge=1, le=80)
    units_per_floor: int = Field(ge=1, le=30)


@router.post("/{property_id}/units")
def make_units(property_id: int, body: UnitsIn, conn: Connection = Depends(get_db),
               user: CurrentUser = Depends(manager_only)) -> dict:
    """Creates units like A-01-01 … (block-floor-number); units that already exist are kept."""
    if not conn.execute(text("SELECT 1 FROM properties WHERE id = :p AND archived_at IS NULL"), {"p": property_id}).scalar():
        raise HTTPException(status_code=404, detail="Property not found (or archived).")
    blocks = [b.strip().upper() for b in body.blocks]
    if any(not re.fullmatch(r"[A-Z]", b) for b in blocks):
        raise HTTPException(status_code=422, detail="Blocks are single letters, e.g. A and B.")
    made = 0
    for block in blocks:
        for floor in range(1, body.floors + 1):
            for number in range(1, body.units_per_floor + 1):
                made += conn.execute(text(
                    "INSERT INTO units (property_id, unit_no, block) VALUES (:p, :u, :b) "
                    "ON CONFLICT (property_id, unit_no) DO NOTHING RETURNING id"),
                    {"p": property_id, "u": f"{block}-{floor:02d}-{number:02d}", "b": block}).rowcount
    audit(conn, user.role, user.id, "make_units", f"property:{property_id}")
    return {**property_info(conn, property_id), "units_made": made}


@router.get("/{property_id}/staff")
def property_staff(property_id: int, conn: Connection = Depends(get_db),
                   user: CurrentUser = Depends(manager_only)) -> list[dict[str, Any]]:
    """Every staff and JMB admin account and whether it may open this property (the management company always may)."""
    rows = conn.execute(text(
        "SELECT s.id, s.email, EXISTS (SELECT 1 FROM property_access a WHERE a.staff_id = s.id "
        "AND a.property_id = :p) AS allowed, s.role FROM staff_users s WHERE s.role IN ('staff', 'admin') "
        "ORDER BY s.role, s.email"),
        {"p": property_id}).mappings().all()
    return [dict(r) for r in rows]


class AccessIn(BaseModel):
    staff_id: int
    allowed: bool


@router.post("/{property_id}/staff")
def set_access(property_id: int, body: AccessIn, conn: Connection = Depends(get_db),
               user: CurrentUser = Depends(manager_only)) -> dict:
    """Give or remove one staff member's access to this property. Kept in the audit log."""
    if not conn.execute(text("SELECT 1 FROM staff_users WHERE id = :s AND role IN ('staff', 'admin')"),
                        {"s": body.staff_id}).scalar():
        raise HTTPException(status_code=422, detail="Pick a staff or JMB admin account.")
    if not conn.execute(text("SELECT 1 FROM properties WHERE id = :p"), {"p": property_id}).scalar():
        raise HTTPException(status_code=404, detail="Property not found.")
    if body.allowed:
        conn.execute(text("INSERT INTO property_access (staff_id, property_id, granted_by) VALUES (:s, :p, :u) "
                          "ON CONFLICT DO NOTHING"), {"s": body.staff_id, "p": property_id, "u": user.id})
    else:
        conn.execute(text("DELETE FROM property_access WHERE staff_id = :s AND property_id = :p"),
                     {"s": body.staff_id, "p": property_id})
    audit(conn, user.role, user.id, "grant_property" if body.allowed else "remove_property",
          f"staff:{body.staff_id}:property:{property_id}")
    return {"staff_id": body.staff_id, "property_id": property_id, "allowed": body.allowed}


@router.post("/{property_id}/resume")
def resume_property(property_id: int, conn: Connection = Depends(get_db),
                    user: CurrentUser = Depends(manager_only)) -> dict:
    """The property is back under our management (FR-46): undo the archive; every record is still there."""
    found = conn.execute(text("UPDATE properties SET archived_at = NULL, active = true WHERE id = :p "
                              "AND archived_at IS NOT NULL RETURNING id"), {"p": property_id}).scalar()
    if found is None:
        raise HTTPException(status_code=404, detail="Property not found (or not archived).")
    audit(conn, user.role, user.id, "resume_property", f"property:{property_id}")
    return property_info(conn, property_id)


@router.get("/{property_id}/export")
def export_property(property_id: int, user: CurrentUser = Depends(manager_only)) -> Response:
    """Every record of the property as CSV files in one ZIP, to hand over to the new management (FR-46)."""
    with get_engine().begin() as conn:  # commit exported_at before the answer, so "Delete" unlocks at once
        code = conn.execute(text("SELECT code FROM properties WHERE id = :p"), {"p": property_id}).scalar()
        if code is None:
            raise HTTPException(status_code=404, detail="Property not found.")
        data = export_zip(conn, property_id)
        audit(conn, user.role, user.id, "export_property", f"property:{property_id}")
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="hunione-{code}.zip"'})


class DeleteIn(BaseModel):
    confirm_code: str = Field(max_length=20)


@router.post("/{property_id}/delete")
def delete_property_route(property_id: int, body: DeleteIn, user: CurrentUser = Depends(manager_only)) -> dict:
    """Permanently removes an archived, exported property and all its records (FR-46). The manager types its code."""
    with get_engine().begin() as conn:
        row = conn.execute(text("SELECT code, archived_at, exported_at FROM properties WHERE id = :p FOR UPDATE"),
                           {"p": property_id}).one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Property not found.")
        if row.archived_at is None:
            raise HTTPException(status_code=409, detail="Archive (hold) the property first.")
        if row.exported_at is None or row.exported_at < row.archived_at:
            raise HTTPException(status_code=409, detail="Download the export first – it is the only copy afterwards.")
        if body.confirm_code.strip().upper() != row.code:
            raise HTTPException(status_code=422, detail=f"Type the property code ({row.code}) to confirm.")
        done = delete_property(conn, property_id)
        audit(conn, user.role, user.id, "delete_property",
              f"property:{property_id}:{row.code}:{done['tickets']} tickets:{done['units']} units")
    remove_photos(done["photos"])  # only after the commit
    return {"id": property_id, "deleted": True, "tickets": done["tickets"], "units": done["units"],
            "residents": done["residents"], "photos": len(done["photos"])}


@router.get("/catalogue")
def service_catalogue(user: CurrentUser = Depends(staff_only)) -> dict:
    return catalogue.catalogue()


@router.get("/{property_id}/services")
def property_services(property_id: int, conn: Connection = Depends(get_db),
                      user: CurrentUser = Depends(staff_only)) -> dict[str, bool]:
    if property_id not in allowed_properties(conn, user):
        raise HTTPException(status_code=404, detail="Property not found.")
    return catalogue.services_of(conn, property_id)


@router.post("/{property_id}/services")
def set_services(property_id: int, body: dict[str, bool], conn: Connection = Depends(get_db),
                 user: CurrentUser = Depends(manager_only)) -> dict[str, bool]:
    """Switch the services this property offers on or off (FR-46)."""
    if not conn.execute(text("SELECT 1 FROM properties WHERE id = :p"), {"p": property_id}).scalar():
        raise HTTPException(status_code=404, detail="Property not found.")
    try:
        result = catalogue.save_services(conn, property_id, body)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    audit(conn, user.role, user.id, "set_services", f"property:{property_id}")
    return result


@router.post("/{property_id}/facilities/template")
def add_facility_template(property_id: int, conn: Connection = Depends(get_db),
                          user: CurrentUser = Depends(manager_only)) -> dict:
    """Adds the standard facilities of the property's type (recommended ones bookable, optional ones switched off)."""
    if not conn.execute(text("SELECT 1 FROM properties WHERE id = :p AND archived_at IS NULL"), {"p": property_id}).scalar():
        raise HTTPException(status_code=404, detail="Property not found (or archived).")
    added = catalogue.add_template_facilities(conn, property_id)
    audit(conn, user.role, user.id, "facility_template", f"property:{property_id}:{added}")
    return {"added": added}
