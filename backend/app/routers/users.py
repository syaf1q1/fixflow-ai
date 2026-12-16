"""Admin: website accounts (FR-20). New accounts get an email link to verify the email and set a password,
so the admin never knows anyone's password. The admin can also change an account's email (FR-31): the new
address must be verified the same way before the account can log in again."""

import re
from typing import Any
import secrets
import smtplib
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.account_links import INVITE_MINUTES, new_account_link
from app.audit import audit
from app.db import get_db
from app.paging import PageArg, SizeArg, answer, window
from app.deps import CurrentUser, require_roles
from app.mailer import MailSettingsError, send_verification_email
from app.security.passwords import hash_password

router = APIRouter(prefix="/users", tags=["users"])
admin_only = require_roles("admin")

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
ROLES = ("staff", "contractor", "admin")


class NewUserIn(BaseModel):
    email: str = Field(min_length=6, max_length=255)
    role: str
    company_id: int | None = None


class EmailIn(BaseModel):
    email: str = Field(min_length=6, max_length=255)


class UserRow(BaseModel):
    id: int
    email: str
    role: str
    company: str | None
    email_verified: bool
    locked: bool
    created_at: datetime


class CompanyRow(BaseModel):
    id: int
    name: str
    trade: str


def _send_link(conn: Connection, user_id: int, email: str) -> None:
    """Make a new one-time link (older unused links stop working) and email it."""
    link = new_account_link(conn, user_id, INVITE_MINUTES)
    try:
        send_verification_email(email, link)
    except (OSError, smtplib.SMTPException, MailSettingsError) as error:
        # Raising rolls back the change too (new account or new email), so the admin can simply try again.
        raise HTTPException(
            status_code=502, detail="Could not send the email. Check Mailpit is running, or the SMTP settings in .env."
        ) from error


def _clean_email(raw: str) -> str:
    email = raw.strip().lower()
    if not EMAIL_PATTERN.match(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    return email


USERS_LIMIT = 500
_USERS_SQL = (
    "SELECT u.id, u.email, u.role, c.name AS company, u.email_verified, "
    "COALESCE(u.locked_until > now(), false) AS locked, u.created_at, count(*) OVER () AS total_count "
    "FROM staff_users u LEFT JOIN contractor_companies c ON c.id = u.company_id ORDER BY u.role, u.email, u.id "
    "LIMIT :limit OFFSET :offset"
)


@router.get("")
def list_users(page: int | None = PageArg, page_size: int = SizeArg, user: CurrentUser = Depends(admin_only),
               conn: Connection = Depends(get_db)) -> Any:
    """Accounts by role, then email (app/paging.py for ?page)."""
    sql, params = _USERS_SQL, window(page, page_size, USERS_LIMIT)
    rows = conn.execute(text(sql), params).mappings().all()
    audit(conn, user.role, user.id, "view_users")
    items = [UserRow(**{k: v for k, v in row.items() if k != "total_count"}).model_dump() for row in rows]
    return answer(conn, sql, params, rows, items, page, page_size)


@router.get("/companies", response_model=list[CompanyRow])
def list_companies(_: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> list[CompanyRow]:
    rows = conn.execute(
        text("SELECT id, name, trade FROM contractor_companies WHERE active ORDER BY name")
    ).mappings().all()
    return [CompanyRow(**row) for row in rows]


@router.post("", status_code=201, response_model=UserRow)
def create_user(body: NewUserIn, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> UserRow:
    email = _clean_email(body.email)
    if body.role not in ROLES:
        raise HTTPException(status_code=422, detail="Role must be staff, contractor or admin.")
    company = None
    if body.role == "contractor":
        company = conn.execute(
            text("SELECT name FROM contractor_companies WHERE id = :id AND active"), {"id": body.company_id}
        ).scalar()
        if company is None:
            raise HTTPException(status_code=422, detail="Choose a company from the JMB contractor panel.")
    elif body.company_id is not None:
        raise HTTPException(status_code=422, detail="Only contractor accounts belong to a company.")
    if conn.execute(text("SELECT 1 FROM staff_users WHERE email = :e"), {"e": email}).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    # Random password nobody knows; the real one is chosen through the email link.
    row = conn.execute(
        text(
            "INSERT INTO staff_users (email, password_hash, role, company_id) VALUES (:e, :p, :r, :c) "
            "RETURNING id, created_at"
        ),
        {"e": email, "p": hash_password(secrets.token_urlsafe(32)), "r": body.role, "c": body.company_id},
    ).mappings().one()
    _send_link(conn, row["id"], email)
    audit(conn, user.role, user.id, "create_user", f"staff_user:{row['id']}")
    return UserRow(id=row["id"], email=email, role=body.role, company=company, email_verified=False, locked=False,
                   created_at=row["created_at"])


@router.post("/{user_id}/resend", status_code=204)
def resend_link(user_id: int, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> None:
    row = conn.execute(
        text("SELECT email, email_verified FROM staff_users WHERE id = :id"), {"id": user_id}
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="No such account.")
    if row["email_verified"]:
        raise HTTPException(status_code=409, detail="This email is already verified.")
    _send_link(conn, user_id, row["email"])
    audit(conn, user.role, user.id, "resend_verification", f"staff_user:{user_id}")


@router.post("/{user_id}/email", response_model=UserRow)
def change_email(
    user_id: int, body: EmailIn, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)
) -> UserRow:
    """New email for an account. It cannot log in until the person opens the link sent to the new address."""
    email = _clean_email(body.email)
    if user_id == user.id:
        raise HTTPException(status_code=409, detail="You cannot change your own email here. Ask another admin.")
    row = conn.execute(
        text(
            "SELECT u.email, u.role, c.name AS company, COALESCE(u.locked_until > now(), false) AS locked, "
            "u.created_at FROM staff_users u LEFT JOIN contractor_companies c ON c.id = u.company_id "
            "WHERE u.id = :id FOR UPDATE OF u"
        ),
        {"id": user_id},
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="No such account.")
    if row["email"] == email:
        raise HTTPException(status_code=422, detail="That is already this account's email.")
    if conn.execute(text("SELECT 1 FROM staff_users WHERE email = :e"), {"e": email}).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    conn.execute(
        text("UPDATE staff_users SET email = :e, email_verified = false WHERE id = :id"), {"e": email, "id": user_id}
    )
    _send_link(conn, user_id, email)
    audit(conn, user.role, user.id, "change_email", f"staff_user:{user_id}")  # no addresses in the audit log
    return UserRow(id=user_id, email=email, role=row["role"], company=row["company"], email_verified=False,
                   locked=row["locked"], created_at=row["created_at"])


@router.post("/{user_id}/unlock", status_code=204)
def unlock(user_id: int, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> None:
    done = conn.execute(
        text("UPDATE staff_users SET failed_logins = 0, locked_until = NULL WHERE id = :id"), {"id": user_id}
    ).rowcount
    if not done:
        raise HTTPException(status_code=404, detail="No such account.")
    audit(conn, user.role, user.id, "unlock_user", f"staff_user:{user_id}")
