"""FR-57: GET /notifications (newest first, filters), GET /notifications/count (the bell's number),
POST /notifications/{id}/read and POST /notifications/read-all. HQ sees every property; JMB admins and staff only
their own properties (app/properties.allowed_properties)."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Connection, text

from app.db import get_db
from app.deps import CurrentUser, require_roles
from app.properties import allowed_properties

office = require_roles("staff", "admin", "manager")
router = APIRouter(prefix="/notifications", tags=["notifications"])
Category = Literal["emergency", "escalated", "holiday", "reopened", "announcement"]

# :all is true for HQ (every property and the company-wide ones); otherwise only the login's properties.
_VISIBLE = "(:all OR n.property_id = ANY(:props))"
_LIST = (
    "SELECT n.id, n.property_id, p.name AS property, n.category, n.urgent, n.title, n.body, n.link, n.created_at, "
    "(r.staff_id IS NOT NULL) AS read FROM notifications n LEFT JOIN properties p ON p.id = n.property_id "
    "LEFT JOIN notification_reads r ON r.notification_id = n.id AND r.staff_id = :u "
    f"WHERE {_VISIBLE} AND (CAST(:prop AS int) IS NULL OR n.property_id = :prop) "
    "AND (CAST(:cat AS text) IS NULL OR n.category = :cat) AND (NOT :unread OR r.staff_id IS NULL) "
    "AND (NOT :urgent OR n.urgent) ORDER BY n.created_at DESC, n.id DESC LIMIT :n OFFSET :o"
)
_UNREAD = (
    "SELECT count(*) AS unread, count(*) FILTER (WHERE n.urgent) AS urgent FROM notifications n "
    f"WHERE {_VISIBLE} AND NOT EXISTS (SELECT 1 FROM notification_reads r WHERE r.notification_id = n.id "
    "AND r.staff_id = :u)"
)
_SEEN = f"SELECT 1 FROM notifications n WHERE n.id = :i AND {_VISIBLE}"
_READ_ALL = (
    "INSERT INTO notification_reads (notification_id, staff_id) SELECT n.id, :u FROM notifications n "
    f"WHERE {_VISIBLE} AND (CAST(:prop AS int) IS NULL OR n.property_id = :prop) ON CONFLICT DO NOTHING"
)


def _scope(conn: Connection, user: CurrentUser) -> dict[str, Any]:
    return {"all": user.role == "manager", "props": allowed_properties(conn, user), "u": user.id}


@router.get("")
def list_notifications(property_id: int | None = None, category: Category | None = None, unread: bool = False,
                       urgent: bool = False, page: int = Query(1, ge=1, le=1000), page_size: int = Query(30, ge=1, le=100),
                       conn: Connection = Depends(get_db), user: CurrentUser = Depends(office)) -> dict[str, Any]:
    scope = _scope(conn, user)
    rows = conn.execute(text(_LIST), {**scope, "prop": property_id, "cat": category, "unread": unread, "urgent": urgent,
                                      "n": page_size + 1, "o": (page - 1) * page_size}).mappings().all()
    counts = conn.execute(text(_UNREAD), scope).one()
    return {"items": [dict(r) for r in rows[:page_size]], "more": len(rows) > page_size, "page": page,
            "unread": counts.unread, "urgent_unread": counts.urgent}


@router.get("/count")
def count(conn: Connection = Depends(get_db), user: CurrentUser = Depends(office)) -> dict[str, int]:
    counts = conn.execute(text(_UNREAD), _scope(conn, user)).one()
    return {"unread": counts.unread, "urgent_unread": counts.urgent}


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, conn: Connection = Depends(get_db), user: CurrentUser = Depends(office)) -> dict:
    scope = _scope(conn, user)
    seen = conn.execute(text(_SEEN),
                        {**scope, "i": notification_id}).scalar()
    if not seen:
        raise HTTPException(status_code=404, detail="Notification not found.")
    conn.execute(text("INSERT INTO notification_reads (notification_id, staff_id) VALUES (:i, :u) "
                      "ON CONFLICT DO NOTHING"), {"i": notification_id, "u": user.id})
    return {"id": notification_id, "read": True}


@router.post("/read-all")
def mark_all_read(property_id: int | None = None, conn: Connection = Depends(get_db),
                  user: CurrentUser = Depends(office)) -> dict[str, int]:
    marked = conn.execute(text(_READ_ALL), {**_scope(conn, user), "prop": property_id}).rowcount
    return {"marked": marked}
