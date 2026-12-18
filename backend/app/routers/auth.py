"""Staff and contractor login for the website (FR-20, NFR-02), and forgot password (FR-31).

Failed logins return a JSONResponse instead of raising an error: raising would roll back the database
transaction, and the failed-login counter and audit row must be saved.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, text

from app.properties import clear_property_cookie
from app.account_links import RESET_MINUTES, new_account_link
from app.audit import audit
from app.config import load_settings
from app.db import get_db
from app.deps import CurrentUser, current_user
from app.mailer import can_deliver, send_password_reset_email
from app.ratelimit import reset_request_allowed
from app.security.lockout import LOCK_MINUTES, after_failed_login, is_locked
from app.security.passwords import DUMMY_HASH, hash_password, password_problem, verify_password
from app.security.tokens import SESSION_COOKIE, create_session_token, hash_link_token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

WRONG_LOGIN = "Wrong email or password."
LOCKED = f"Too many wrong tries. This account is locked for {LOCK_MINUTES} minutes."
# The same answer whether or not the email has an account, so the page cannot be used to find accounts.
RESET_SENT = (f"If this email has a HuniOne account, a link to reset the password is on its way. "
              f"It works once, for {RESET_MINUTES} minutes. Check your spam folder too.")


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class VerifyIn(BaseModel):
    token: str = Field(min_length=20, max_length=100)
    password: str = Field(min_length=1, max_length=128)


class ForgotIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)


class MessageOut(BaseModel):
    detail: str


class UserOut(BaseModel):
    id: int
    email: str
    role: str
    company_id: int | None


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": message})


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response, conn: Connection = Depends(get_db)) -> UserOut | JSONResponse:
    now = datetime.now(UTC)
    row = conn.execute(
        text(
            "SELECT id, email, password_hash, role, company_id, email_verified, failed_logins, locked_until "
            "FROM staff_users WHERE email = :email AND deactivated_at IS NULL FOR UPDATE"
        ),
        {"email": body.email.strip().lower()},
    ).mappings().first()

    if row is None:
        verify_password(body.password, DUMMY_HASH)  # same time as a real check
        audit(conn, "system", None, "login_failed", "unknown_email")
        return _error(401, WRONG_LOGIN)

    target = f"staff_user:{row['id']}"
    if is_locked(row["locked_until"], now):
        audit(conn, row["role"], row["id"], "login_blocked_locked", target)
        return _error(423, LOCKED)

    if not verify_password(body.password, row["password_hash"]):
        failed, locked_until = after_failed_login(row["failed_logins"], now)
        conn.execute(
            text("UPDATE staff_users SET failed_logins = :f, locked_until = :l WHERE id = :id"),
            {"f": failed, "l": locked_until, "id": row["id"]},
        )
        audit(conn, row["role"], row["id"], "account_locked" if locked_until else "login_failed", target)
        return _error(423, LOCKED) if locked_until else _error(401, WRONG_LOGIN)

    if not row["email_verified"]:
        audit(conn, row["role"], row["id"], "login_unverified", target)
        return _error(403, "Verify your email first: open the link in the email we sent you.")

    conn.execute(
        text("UPDATE staff_users SET failed_logins = 0, locked_until = NULL WHERE id = :id"), {"id": row["id"]}
    )
    audit(conn, row["role"], row["id"], "login_ok", target)

    settings = load_settings()
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(row["id"], row["role"], now),
        max_age=settings.session_hours * 3600,
        httponly=True,  # page scripts cannot read it, so an XSS bug cannot steal the login
        samesite="strict",  # not sent from other sites (CSRF protection)
        secure=settings.cookie_secure,
        path="/",
    )
    clear_property_cookie(response)  # FR-55: a new login never inherits the property the last one had open
    return UserOut(id=row["id"], email=row["email"], role=row["role"], company_id=row["company_id"])


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    clear_property_cookie(response)  # FR-55: the next login starts on its own home (the manager: all properties)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser = Depends(current_user)) -> UserOut:
    return UserOut(id=user.id, email=user.email, role=user.role, company_id=user.company_id)


@router.post("/verify-email", status_code=204)
def verify_email(body: VerifyIn, conn: Connection = Depends(get_db)) -> None:
    """Opened from the email link: checks the one-time token, sets the password and marks the email verified."""
    problem = password_problem(body.password)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    row = conn.execute(
        text(
            "SELECT v.id, v.user_id, u.role FROM email_verifications v JOIN staff_users u ON u.id = v.user_id "
            "WHERE v.token_hash = :h AND v.used_at IS NULL AND v.expires_at > now() FOR UPDATE OF v"
        ),
        {"h": hash_link_token(body.token)},
    ).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=400,
            detail="This link is wrong, already used or expired. Use \"Forgot password?\" on the login page "
                   "for a new one, or ask the admin.",
        )
    conn.execute(text("UPDATE email_verifications SET used_at = now() WHERE id = :id"), {"id": row["id"]})
    conn.execute(
        text(
            "UPDATE staff_users SET password_hash = :p, email_verified = true, failed_logins = 0, locked_until = NULL "
            "WHERE id = :id"
        ),
        {"p": hash_password(body.password), "id": row["user_id"]},
    )
    audit(conn, row["role"], row["user_id"], "email_verified", f"staff_user:{row['user_id']}")


def _send_reset(to: str, link: str) -> None:
    """Runs after the answer, so the answer takes the same time whether or not the account exists."""
    try:
        send_password_reset_email(to, link)
    except Exception as error:  # noqa: BLE001 - SMTP down or wrong settings: the person can simply ask again
        logger.warning("Password reset email not sent: %s", type(error).__name__)


@router.post("/forgot-password", response_model=MessageOut)
def forgot_password(body: ForgotIn, background: BackgroundTasks, conn: Connection = Depends(get_db)) -> MessageOut:
    """Emails a one-time link (30 minutes) to choose a new password. Always gives the same answer."""
    email = body.email.strip().lower()
    allowed = reset_request_allowed(email)  # counted for every address, known or not
    row = conn.execute(
        text("SELECT id, role FROM staff_users WHERE email = :e AND deactivated_at IS NULL"), {"e": email}
    ).mappings().first()
    if row is None:
        audit(conn, "system", None, "password_reset_unknown_email")
        return MessageOut(detail=RESET_SENT)
    target = f"staff_user:{row['id']}"
    if not allowed or not can_deliver(email):
        audit(conn, row["role"], row["id"], "password_reset_refused", target)  # hourly limit, or a .test address
        return MessageOut(detail=RESET_SENT)
    link = new_account_link(conn, row["id"], RESET_MINUTES, reset=True)
    background.add_task(_send_reset, email, link)
    audit(conn, row["role"], row["id"], "password_reset_requested", target)
    return MessageOut(detail=RESET_SENT)
