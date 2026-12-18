"""Who is calling? Used by every website route (NFR-01: checked on the server for every request)."""

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy import Connection, text

from app.db import get_db
from app.security.tokens import SESSION_COOKIE, read_session_token


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    role: str  # staff, contractor or admin
    company_id: int | None  # only for contractors; always taken from here, never from the request


def current_user(request: Request, conn: Connection = Depends(get_db)) -> CurrentUser:
    user_id = read_session_token(request.cookies.get(SESSION_COOKIE, ""))
    if user_id is None:
        raise HTTPException(status_code=401, detail="Please log in.")
    row = conn.execute(
        text("SELECT id, email, role, company_id, email_verified FROM staff_users WHERE id = :id "
             "AND deactivated_at IS NULL"),
        {"id": user_id},
    ).mappings().first()
    if row is None or not row["email_verified"]:
        raise HTTPException(status_code=401, detail="Please log in.")
    return CurrentUser(id=row["id"], email=row["email"], role=row["role"], company_id=row["company_id"])


def require_roles(*roles: str) -> Callable[..., CurrentUser]:
    # FR-45: the management company ("manager") may also do everything a JMB admin may.
    allowed = set(roles) | ({"manager"} if "admin" in roles else set())

    def check(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in allowed:
            raise HTTPException(status_code=403, detail="You do not have access to this page.")
        return user

    return check
