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
from app.db import get_db, get_engine
from app.paging import PageArg, SizeArg, answer, window
from app.properties import allowed_properties, check_property, optional_property
from app.deps import CurrentUser, require_roles
from app.mailer import MailSettingsError, send_verification_email
from app.security.passwords import hash_password

router = APIRouter(prefix="/users", tags=["users"])
admin_only = require_roles("admin")

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
ROLES = ("staff", "contractor", "admin", "manager")


class NewUserIn(BaseModel):
    email: str = Field(min_length=6, max_length=255)
    role: str
    company_id: int | None = None
    property_id: int | None = None  # staff and JMB admins: the property they work in (default: the one selected now)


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
    active: bool = True
    properties: str | None = None  # the properties a staff account or JMB admin may open
    can_change: bool = False  # whether the person looking at the list may change this account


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
    "COALESCE(u.locked_until > now(), false) AS locked, u.created_at, u.deactivated_at IS NULL AS active, "
    "(SELECT string_agg(p.name, ', ' ORDER BY p.name) FROM property_access a JOIN properties p ON p.id = a.property_id "
    "WHERE a.staff_id = u.id) AS properties, "
    # the same rule as _own_property: a JMB admin changes staff and contractors who belong only to their property
    "(u.id <> :me AND (:everyone OR (u.role = 'staff' AND EXISTS (SELECT 1 FROM property_access a WHERE a.staff_id = u.id) "
    "AND NOT EXISTS (SELECT 1 FROM property_access a WHERE a.staff_id = u.id AND NOT a.property_id = ANY(:props))) "
    "OR (u.role = 'contractor' AND EXISTS (SELECT 1 FROM company_properties cp WHERE cp.company_id = u.company_id) "
    "AND NOT EXISTS (SELECT 1 FROM company_properties cp WHERE cp.company_id = u.company_id "
    "AND NOT cp.property_id = ANY(:props))))) AS can_change, "
    "count(*) OVER () AS total_count "
    "FROM staff_users u LEFT JOIN contractor_companies c ON c.id = u.company_id "
    "WHERE :everyone OR u.id = :me "
    "OR (u.role IN ('staff', 'admin') AND EXISTS (SELECT 1 FROM property_access a WHERE a.staff_id = u.id "
    "AND a.property_id = ANY(:props))) "
    "OR (u.role = 'contractor' AND EXISTS (SELECT 1 FROM company_properties cp WHERE cp.company_id = u.company_id "
    "AND cp.property_id = ANY(:props))) "
    "ORDER BY (u.deactivated_at IS NOT NULL), u.role, u.email, u.id "
    "LIMIT :limit OFFSET :offset"
)


@router.get("")
def list_users(page: int | None = PageArg, page_size: int = SizeArg, user: CurrentUser = Depends(admin_only),
               conn: Connection = Depends(get_db)) -> Any:
    """Accounts by role, then email (app/paging.py for ?page). A JMB admin sees only their own property's staff and
    the contractors that serve it; the management company sees everyone."""
    sql = _USERS_SQL
    params = {**window(page, page_size, USERS_LIMIT), "everyone": user.role == "manager", "me": user.id,
              "props": allowed_properties(conn, user)}
    rows = conn.execute(text(sql), params).mappings().all()
    audit(conn, user.role, user.id, "view_users")
    items = [UserRow(**{k: v for k, v in row.items() if k != "total_count"}).model_dump() for row in rows]
    return answer(conn, sql, params, rows, items, page, page_size)


def _serves(conn: Connection, company_id: int | None, props: list[int]) -> bool:
    return bool(conn.execute(text("SELECT 1 FROM company_properties WHERE company_id = :c AND property_id = ANY(:p)"),
                             {"c": company_id, "p": props}).first())


def _own_property(conn: Connection, user: CurrentUser, user_id: int) -> None:
    """A JMB admin changes only accounts of their own property: staff who work only there, and contractors of a
    company that serves it. Others look like they do not exist. The management company may change every account."""
    if user.role == "manager":
        return
    target = conn.execute(text("SELECT role, company_id FROM staff_users WHERE id = :u"), {"u": user_id}).mappings().first()
    props = allowed_properties(conn, user)
    if target is None:
        raise HTTPException(status_code=404, detail="No such account.")
    if target["role"] in ("admin", "manager") and user_id != user.id:  # another JMB admin: management company only
        raise HTTPException(status_code=403, detail="Only the management company can change JMB admin or manager accounts.")
    if target["role"] == "contractor":  # a company shared with other properties: the management company decides
        theirs = set(conn.execute(text("SELECT property_id FROM company_properties WHERE company_id = :c"),
                                  {"c": target["company_id"]}).scalars())
        ok = bool(theirs) and theirs <= set(props)
    else:
        theirs = set(conn.execute(text("SELECT property_id FROM property_access WHERE staff_id = :u"),
                                  {"u": user_id}).scalars())
        ok = bool(theirs) and theirs <= set(props)
    if not ok:
        raise HTTPException(status_code=404, detail="No such account.")


@router.get("/companies", response_model=list[CompanyRow])
def list_companies(_: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> list[CompanyRow]:
    rows = conn.execute(
        text("SELECT id, name, trade FROM contractor_companies c WHERE active AND (:everyone OR EXISTS "
             "(SELECT 1 FROM company_properties cp WHERE cp.company_id = c.id AND cp.property_id = ANY(:props))) "
             "ORDER BY name"),
        {"everyone": _.role == "manager", "props": allowed_properties(conn, _)},
    ).mappings().all()
    return [CompanyRow(**row) for row in rows]


@router.post("", status_code=201, response_model=UserRow)
def create_user(body: NewUserIn, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db),
                property_id: int | None = Depends(optional_property)) -> UserRow:
    email = _clean_email(body.email)
    if body.role not in ROLES:
        raise HTTPException(status_code=422, detail="Role must be staff, contractor, admin or manager.")
    if body.role in ("admin", "manager") and user.role != "manager":  # FR-45
        raise HTTPException(status_code=403, detail="Only the management company can add JMB admins or managers.")
    company = None
    if body.role == "contractor":
        company = conn.execute(
            text("SELECT name FROM contractor_companies WHERE id = :id AND active"), {"id": body.company_id}
        ).scalar()
        if company is None:
            raise HTTPException(status_code=422, detail="Choose a company from the JMB contractor panel.")
        if user.role != "manager" and not _serves(conn, body.company_id, allowed_properties(conn, user)):
            raise HTTPException(status_code=403, detail="This company does not serve your property.")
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
    if body.role in ("staff", "admin"):  # FR-44/45: the property chosen on the form (else the one selected now)
        if body.property_id is not None:
            check_property(conn, user, body.property_id)  # only a property the inviter may open
            property_id = body.property_id
        if property_id is None:
            raise HTTPException(status_code=422, detail="Choose the property this account is for.")
        conn.execute(text("INSERT INTO property_access (staff_id, property_id, granted_by) VALUES (:s, :p, :u)"),
                     {"s": row["id"], "p": property_id, "u": user.id})
    _send_link(conn, row["id"], email)
    audit(conn, user.role, user.id, "create_user", f"staff_user:{row['id']}")
    return UserRow(id=row["id"], email=email, role=body.role, company=company, email_verified=False, locked=False,
                   created_at=row["created_at"])


@router.post("/{user_id}/resend", status_code=204)
def resend_link(user_id: int, user: CurrentUser = Depends(admin_only), conn: Connection = Depends(get_db)) -> None:
    _own_property(conn, user, user_id)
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
    _own_property(conn, user, user_id)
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
    _own_property(conn, user, user_id)
    done = conn.execute(
        text("UPDATE staff_users SET failed_logins = 0, locked_until = NULL WHERE id = :id"), {"id": user_id}
    ).rowcount
    if not done:
        raise HTTPException(status_code=404, detail="No such account.")
    audit(conn, user.role, user.id, "unlock_user", f"staff_user:{user_id}")


# FR-46: switch an account off, back on, or remove it. A JMB admin manages staff and contractor logins; only the
# management company manages JMB admins and managers. Nobody switches off or removes their own account.
_HISTORY = (  # rows that name this account: when any exist the account is anonymised instead of deleted
    "SELECT EXISTS (SELECT 1 FROM complaints WHERE logged_by = :u OR approved_by = :u) "
    "OR EXISTS (SELECT 1 FROM jobs WHERE assigned_by = :u OR quote_approved_by = :u) "
    "OR EXISTS (SELECT 1 FROM assets WHERE created_by = :u) "
    "OR EXISTS (SELECT 1 FROM renovation_applications WHERE reviewed_by = :u) "
    "OR EXISTS (SELECT 1 FROM fee_invoices WHERE issued_by = :u) OR EXISTS (SELECT 1 FROM fee_payments WHERE recorded_by = :u) "
    "OR EXISTS (SELECT 1 FROM facility_closures WHERE created_by = :u) OR EXISTS (SELECT 1 FROM bookings WHERE decided_by = :u) "
    "OR EXISTS (SELECT 1 FROM water_readings WHERE read_by = :u OR verified_by = :u) "
    "OR EXISTS (SELECT 1 FROM water_reading_changes WHERE changed_by = :u)"
)


def _target(conn: Connection, user: CurrentUser, user_id: int) -> dict[str, Any]:
    row = conn.execute(text("SELECT id, role, deactivated_at FROM staff_users WHERE id = :u FOR UPDATE"),
                       {"u": user_id}).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="No such account.")
    if user_id == user.id:
        raise HTTPException(status_code=409, detail="You cannot switch off or remove your own account.")
    if row["role"] in ("admin", "manager") and user.role != "manager":
        raise HTTPException(status_code=403, detail="Only the management company can change JMB admin or manager accounts.")
    _own_property(conn, user, user_id)
    return dict(row)


def switch_off(conn: Connection, user_id: int) -> None:
    """No login, no links, no emails: every list of people filters on email_verified, which goes false here."""
    conn.execute(text("UPDATE staff_users SET deactivated_at = COALESCE(deactivated_at, now()), email_verified = false "
                      "WHERE id = :u"), {"u": user_id})
    conn.execute(text("DELETE FROM email_verifications WHERE user_id = :u"), {"u": user_id})
    conn.execute(text("UPDATE complaints SET owner_id = NULL WHERE owner_id = :u"), {"u": user_id})


@router.post("/{user_id}/deactivate", status_code=204)
def deactivate(user_id: int, user: CurrentUser = Depends(admin_only)) -> None:
    """Stops the account at once (left the company, contract ended). History keeps the account's name."""
    with get_engine().begin() as conn:
        _target(conn, user, user_id)
        switch_off(conn, user_id)
        audit(conn, user.role, user.id, "deactivate_user", f"staff_user:{user_id}")


@router.post("/{user_id}/reactivate", status_code=204)
def reactivate(user_id: int, user: CurrentUser = Depends(admin_only)) -> None:
    """Back on: the person gets a new link to choose a password (the old one is not trusted any more)."""
    with get_engine().begin() as conn:
        row = _target(conn, user, user_id)
        if row["deactivated_at"] is None:
            raise HTTPException(status_code=409, detail="This account is already active.")
        email = conn.execute(text("UPDATE staff_users SET deactivated_at = NULL, failed_logins = 0, locked_until = NULL "
                                  "WHERE id = :u RETURNING email"), {"u": user_id}).scalar_one()
        if email.endswith("@removed.invalid"):
            raise HTTPException(status_code=409, detail="A removed account cannot come back. Add a new account.")
        _send_link(conn, user_id, email)
        audit(conn, user.role, user.id, "reactivate_user", f"staff_user:{user_id}")


@router.post("/{user_id}/remove")
def remove(user_id: int, user: CurrentUser = Depends(admin_only)) -> dict[str, Any]:
    """Deletes the account. If tickets, jobs or payments name it, its email is wiped instead (shown as a removed account),
    so the history stays correct and no personal data is kept."""
    with get_engine().begin() as conn:
        _target(conn, user, user_id)
        switch_off(conn, user_id)
        conn.execute(text("DELETE FROM property_access WHERE staff_id = :u"), {"u": user_id})
        conn.execute(text("UPDATE property_access SET granted_by = NULL WHERE granted_by = :u"), {"u": user_id})
        if conn.execute(text(_HISTORY), {"u": user_id}).scalar():
            conn.execute(text("UPDATE staff_users SET email = 'removed-' || id || '@removed.invalid', password_hash = :p, "
                              "company_id = NULL WHERE id = :u"),
                         {"u": user_id, "p": hash_password(secrets.token_urlsafe(32))})
            kept = True
        else:
            conn.execute(text("DELETE FROM staff_users WHERE id = :u"), {"u": user_id})
            kept = False
        audit(conn, user.role, user.id, "remove_user", f"staff_user:{user_id}")
    return {"id": user_id, "removed": True, "history_kept": kept}
