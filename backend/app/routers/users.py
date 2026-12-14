"""Admin: website accounts (FR-20). New accounts get an email link to verify the email and set a password,
so the admin never knows anyone's password."""

import re
import secrets
import smtplib
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.audit import audit
from app.config import load_settings
from app.db import get_db
from app.deps import CurrentUser, require_roles
from app.mailer import MailSettingsError, send_verification_email
from app.security.passwords import hash_password
from app.security.tokens import hash_link_token, new_link_token

router = APIRouter(prefix="/users", tags=["users"])
admin_only = require_roles("admin")

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
ROLES = ("staff", "contractor", "admin")
LINK_HOURS = 48


class NewUserIn(BaseModel):
    email: str = Field(min_length=6, max_length=255)
    role: str
    company_id: int | None = None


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
    conn.execute(
        text("UPDATE email_verifications SET used_at = now() WHERE user_id = :u AND used_at IS NULL"), {"u": user_id}
    )
    token = new_link_token()
    conn.execute(
        text(
            "INSERT INTO email_verifications (user_id, token_hash, expires_at) "
            "VALUES (:u, :h, now() + make_interval(hours => :hours))"
        ),
        {"u": user_id, "h": hash_link_token(token), "hours": LINK_HOURS},
    )
    try:
        send_verification_email(email, f"{load_settings().web_base_url}/verify-email?token={token}")
    except (OSError, smtplib.SMTPException, MailSettingsError) as error:
        # Raising rolls back the new account too, so the admin can simply try again.
        raise HTTPException(
            status_code=502, detail="Could not send the email. Check Mailpit is running, or the SMTP settings in .env."
        ) from error


@router.get("", response_model=list[UserRow])
def list_users(user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> list[UserRow]:
    rows = conn.execute(
        text(
            "SELECT u.id, u.email, u.role, c.name AS company, u.email_verified, "
            "COALESCE(u.locked_until > now(), false) AS locked, u.created_at "
            "FROM staff_users u LEFT JOIN contractor_companies c ON c.id = u.company_id ORDER BY u.role, u.email"
        )
    ).mappings().all()
    audit(conn, user.role, user.id, "view_users")
    return [UserRow(**row) for row in rows]


@router.get("/companies", response_model=list[CompanyRow])
def list_companies(_: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> list[CompanyRow]:
    rows = conn.execute(
        text("SELECT id, name, trade FROM contractor_companies WHERE active ORDER BY name")
    ).mappings().all()
    return [CompanyRow(**row) for row in rows]


@router.post("", status_code=201, response_model=UserRow)
def create_user(body: NewUserIn, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> UserRow:
    email = body.email.strip().lower()
    if not EMAIL_PATTERN.match(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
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


@router.post("/{user_id}/unlock", status_code=204)
def unlock(user_id: int, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> None:
    done = conn.execute(
        text("UPDATE staff_users SET failed_logins = 0, locked_until = NULL WHERE id = :id"), {"id": user_id}
    ).rowcount
    if not done:
        raise HTTPException(status_code=404, detail="No such account.")
    audit(conn, user.role, user.id, "unlock_user", f"staff_user:{user_id}")
