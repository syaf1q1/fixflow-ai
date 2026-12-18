"""Admin: the audit log (FR-25). Who viewed or changed what, and when.

Read-only: nobody can change or delete audit rows through the website. Residents are shown by unit only
(never their Telegram id); staff and contractors by their login email. Opening this page is itself audited.
"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Connection, text

from app.audit import audit
from app.db import get_db
from app.paging import PageArg, SizeArg, answer, window
from app.deps import CurrentUser, require_roles

admin_only = require_roles("admin")
router = APIRouter(prefix="/audit", tags=["audit"], dependencies=[Depends(admin_only)])

ActorType = Literal["resident", "staff", "contractor", "admin", "manager", "system"]

_SQL = """
SELECT a.id, a.created_at, a.actor_type, a.action, a.target,
       CASE WHEN a.actor_type = 'resident' THEN 'Resident ' || COALESCE(u.unit_no, '(unknown)')
            WHEN a.actor_type IN ('staff', 'contractor', 'admin', 'manager') THEN COALESCE(s.email, 'deleted account')
            ELSE 'System' END AS actor, count(*) OVER () AS total_count
FROM audit_log a
LEFT JOIN staff_users s ON a.actor_type IN ('staff', 'contractor', 'admin', 'manager') AND s.id = a.actor_id
LEFT JOIN residents r ON a.actor_type = 'resident' AND r.id = a.actor_id
LEFT JOIN units u ON u.id = r.unit_id
WHERE {where}
ORDER BY a.id DESC
LIMIT :limit OFFSET :offset
"""


@router.get("")
def audit_log(
    actor_type: ActorType | None = None,
    action: str | None = Query(default=None, max_length=50, pattern=r"^[a-z_]+$"),
    target: str | None = Query(default=None, max_length=50, description="e.g. complaint:123 or renovation:8"),
    limit: int = Query(default=200, ge=1, le=500),
    page: int | None = PageArg,
    page_size: int = SizeArg,
    conn: Connection = Depends(get_db),
    user: CurrentUser = Depends(admin_only),
) -> Any:
    """The newest rows first. Filters are passed to SQL as parameters (NFR-04). ?page: app/paging.py."""
    where, params = ["true"], window(page, page_size, limit)
    for name, value in (("actor_type", actor_type), ("action", action), ("target", target)):
        if value:
            where.append(f"a.{name} = :{name}")  # column names come from this fixed list
            params[name] = value.strip()
    sql = _SQL.format(where=" AND ".join(where))
    rows = conn.execute(text(sql), params).mappings().all()
    audit(conn, user.role, user.id, "view_audit_log")
    items = [{k: v for k, v in row.items() if k != "total_count"} for row in rows]
    return answer(conn, sql, params, rows, items, page, page_size)
