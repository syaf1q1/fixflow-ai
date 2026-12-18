"""Several properties with separate data (FR-44, improvement guide item 3).

- The management company ("manager", FR-45) may open every property that is not archived.
- JMB admins and staff may open only the properties in property_access (given on the Properties page).
- Contractors are not tied to a property: their company's jobs come from any property.
- The management company starts with NO property selected (FR-55): its Portfolio covers all of them, and every
  property page answers 409 "choose a property" until it opens one, so nothing lands in the wrong JMB by accident.
  Logging in or out forgets the choice. JMB admins and staff open their (first) property at once.
- The selected property is a cookie (ff_property). It is only a choice: every request checks it again against what
  this login may open, so a changed cookie or a direct link to another property's ticket never shows its data.
"""

from typing import Any

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import Connection, text

from app.db import get_db
from app.deps import CurrentUser, current_user

PROPERTY_COOKIE = "ff_property"


def allowed_properties(conn: Connection, user: CurrentUser) -> list[int]:
    if user.role == "manager":
        sql = "SELECT id FROM properties WHERE archived_at IS NULL ORDER BY id"
        return list(conn.execute(text(sql)).scalars())
    if user.role in ("staff", "admin"):
        return list(conn.execute(text(
            "SELECT p.id FROM property_access a JOIN properties p ON p.id = a.property_id "
            "WHERE a.staff_id = :u AND p.archived_at IS NULL ORDER BY p.id"), {"u": user.id}).scalars())
    return []


def chosen_property(request: Request, conn: Connection, user: CurrentUser) -> int:
    allowed = allowed_properties(conn, user)
    if not allowed:
        raise HTTPException(status_code=403, detail="Your account has no property yet. Ask an admin for access.")
    try:
        wanted = int(request.cookies.get(PROPERTY_COOKIE, ""))
    except ValueError:
        wanted = 0
    if wanted in allowed:
        return wanted
    if user.role == "manager":
        raise HTTPException(status_code=409, detail="Choose a property first: HQ Dashboard → Open dashboard.")
    return allowed[0]


def optional_property(request: Request, conn: Connection = Depends(get_db),
                      user: CurrentUser = Depends(current_user)) -> int | None:
    """Like current_property, but None while the management company is on its all-properties overview."""
    try:
        return chosen_property(request, conn, user)
    except HTTPException as error:
        if error.status_code == 409:
            return None
        raise


def current_property(request: Request, conn: Connection = Depends(get_db),
                     user: CurrentUser = Depends(current_user)) -> int:
    """FastAPI dependency: the property this request works on (always one this login may open)."""
    return chosen_property(request, conn, user)


def check_property(conn: Connection, user: CurrentUser, property_id: int | None) -> None:
    """A record of another property looks like it does not exist (no hint that it is there)."""
    if property_id is None or property_id not in allowed_properties(conn, user):
        raise HTTPException(status_code=404, detail="Not found.")


def ticket_access(request: Request, conn: Connection = Depends(get_db), user: CurrentUser = Depends(current_user)) -> None:
    """Router dependency for every /complaints/{complaint_id}/... route: the ticket must be in a property this login
    may open. Also used on routes without a ticket id (then it does nothing)."""
    complaint_id = request.path_params.get("complaint_id")
    if complaint_id is None or user.role not in ("staff", "admin", "manager"):
        return
    try:
        number = int(complaint_id)
    except ValueError:
        return  # FastAPI answers 422 for a wrong id
    found = conn.execute(text("SELECT property_id FROM complaints WHERE id = :c"), {"c": number}).scalar()
    if found is not None:  # a missing ticket gets the route's own 404
        check_property(conn, user, found)


def property_info(conn: Connection, property_id: int) -> dict[str, Any]:
    row = conn.execute(text(
        "SELECT p.id, p.code, p.name, p.kind, p.address, p.active, p.archived_at, p.guardhouse_phone, p.office_phone, "
        "p.office_email, p.office_hours, p.latitude::float AS latitude, p.longitude::float AS longitude, "
        "p.state, p.city, p.postcode, "
        "(SELECT count(*) FROM units u WHERE u.property_id = p.id) AS units, "
        "(SELECT count(DISTINCT u.block) FROM units u WHERE u.property_id = p.id) AS blocks "
        "FROM properties p WHERE p.id = :p"), {"p": property_id}).mappings().one()
    return dict(row)


def clear_property_cookie(response: Response) -> None:
    response.delete_cookie(PROPERTY_COOKIE, path="/")


def set_property_cookie(response: Response, property_id: int, secure: bool) -> None:
    response.set_cookie(PROPERTY_COOKIE, str(property_id), httponly=True, samesite="strict", secure=secure,
                        max_age=60 * 60 * 24 * 365, path="/")


def access_by(param: str, property_sql: str):  # noqa: ANN201 - returns a FastAPI dependency
    """Router dependency like ticket_access for other records: `property_sql` reads the record's property with :i.
    Example: access_by("application_id", "SELECT u.property_id FROM renovation_applications a JOIN units u ...")."""

    def check(request: Request, conn: Connection = Depends(get_db), user: CurrentUser = Depends(current_user)) -> None:
        value = request.path_params.get(param)
        if value is None or user.role not in ("staff", "admin", "manager"):
            return
        try:
            number = int(value)
        except ValueError:
            return
        found = conn.execute(text(property_sql), {"i": number}).scalar()
        if found is not None:
            check_property(conn, user, found)

    return check
