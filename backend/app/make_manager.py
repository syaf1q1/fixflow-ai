"""Create the first management-company login (FR-45). Only a manager can add managers on the website, so the very
first one is made here. The account gets an email with a one-time link to choose its password (like every invite).

Run once (Anaconda Prompt, backend folder):  python -m app.make_manager your.address+manager@gmail.com
An existing account with that email is turned into a manager instead (its password stays).
"""

import re
import secrets
import sys

from sqlalchemy import text

from app.account_links import INVITE_MINUTES, new_account_link
from app.audit import audit
from app.db import get_engine
from app.mailer import send_verification_email
from app.security.passwords import hash_password

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def make_manager(email: str) -> str:
    email = email.strip().lower()
    if not EMAIL.match(email):
        raise ValueError("Give a valid email address.")
    with get_engine().begin() as conn:
        found = conn.execute(text("SELECT id FROM staff_users WHERE email = :e"), {"e": email}).scalar()
        if found:
            conn.execute(text("UPDATE staff_users SET role = 'manager', company_id = NULL WHERE id = :i"), {"i": found})
            audit(conn, "system", None, "make_manager", f"staff:{found}")
            return f"{email} is now a manager (management company). Log in as before."
        # Random password nobody knows; the real one is chosen through the email link (as for website invites).
        user_id = conn.execute(text("INSERT INTO staff_users (email, password_hash, role) VALUES (:e, :p, 'manager') "
                                    "RETURNING id"), {"e": email, "p": hash_password(secrets.token_urlsafe(32))}).scalar_one()
        link = new_account_link(conn, user_id, INVITE_MINUTES)
        audit(conn, "system", None, "make_manager", f"staff:{user_id}")
    send_verification_email(email, link)
    return f"Manager account made for {email}. Open the email link (48 hours) to choose the password."


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m app.make_manager your.address+manager@gmail.com")
    try:
        print(make_manager(sys.argv[1]))
    except ValueError as error:
        sys.exit(str(error))
