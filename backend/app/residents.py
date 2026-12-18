"""Resident registration by email and phone (FR-47).

1. The office adds a resident: name, email, phone, unit, owner or tenant (website, Residents page).
2. The resident gets an email link (7 days). The page shows their details; they press "Confirm".
3. In Telegram they press "Share my phone number" – Telegram's own button, so it sends the number of the account that
   presses it (we also check contact.user_id is the sender). The bot finds the confirmed resident with that number and
   links the Telegram account to their unit. The unit decides the property, so every later message is in the right one.
4. Moving out removes the Telegram link (the bot stops knowing them) and keeps their tickets with the unit.
The older one-time unit codes still work for residents added before this.
"""

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from app.audit import audit
from app.config import load_settings
from app.mailer import can_deliver, layout, send_email

LINK_DAYS = 7
PHONE_DIGITS = re.compile(r"^\d{9,15}$")


def normalise_phone(raw: str) -> str | None:
    """'012-345 6789', '+60 12 345 6789' and '60123456789' all become '60123456789' (Malaysia when it starts with 0)."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0"):
        digits = "60" + digits[1:]
    return digits if PHONE_DIGITS.match(digits) else None


def masked(phone: str) -> str:
    """60123456789 -> +60 12-*** 6789 (shown on the email page, which anyone holding the link can open)."""
    return f"+{phone[:2]} {phone[2:4]}-*** {phone[-4:]}"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_link(conn: Connection, profile_id: int) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(text("UPDATE resident_profiles SET token_hash = :h, token_expires_at = :e WHERE id = :i"),
                 {"h": _hash(token), "e": datetime.now(UTC) + timedelta(days=LINK_DAYS), "i": profile_id})
    return f"{load_settings().web_base_url}/resident-verify?token={token}"


def send_invite(profile: dict[str, Any], link: str) -> bool:
    """Returns False when the address cannot get mail (a reserved test domain with a real mail server)."""
    if not can_deliver(profile["email"]):
        return False
    body, html = layout(
        "Confirm your resident details",
        ["Please check the details your management office added for you. "
         f"The confirmation link expires in {LINK_DAYS} days."],
        rows=[("Name", profile["full_name"]), ("Unit", profile["unit_no"]), ("Property", profile["property"])],
        button=("Confirm my details", link),
        property_name=profile["property"],
        greeting=f"Hello {profile['full_name']},",
        after=['After confirming, open HuniOne on Telegram and tap “Share my phone number”.',
               "If these details aren’t yours, you can ignore this email."],
    )
    send_email(profile["email"], "HuniOne: confirm your resident details", body, html)
    return True


PROFILE_SQL = (
    "SELECT r.id, r.full_name, r.email, r.phone, r.occupant, r.email_verified_at, r.moved_out_at, r.resident_id, "
    "r.created_at, u.unit_no, u.property_id, p.name AS property "
    "FROM resident_profiles r JOIN units u ON u.id = r.unit_id JOIN properties p ON p.id = u.property_id"
)


def profile(conn: Connection, profile_id: int) -> dict[str, Any] | None:
    row = conn.execute(text(PROFILE_SQL + " WHERE r.id = :i"), {"i": profile_id}).mappings().first()
    return dict(row) if row else None


def by_token(conn: Connection, token: str) -> dict[str, Any] | None:
    row = conn.execute(text(PROFILE_SQL + " WHERE r.token_hash = :h AND r.token_expires_at > now() "
                                          "AND r.moved_out_at IS NULL"), {"h": _hash(token)}).mappings().first()
    return dict(row) if row else None


def link_telegram(conn: Connection, telegram_user_id: int, chat_id: int, phone_raw: str) -> tuple[str, dict | None]:
    """The bot got a shared phone number. Returns (outcome, profile): linked, already, not_confirmed, unknown."""
    phone = normalise_phone(phone_raw)
    row = None
    if phone:
        row = conn.execute(text(PROFILE_SQL + " WHERE r.phone = :ph AND r.moved_out_at IS NULL FOR UPDATE OF r"),
                           {"ph": phone}).mappings().first()
    if row is None:
        audit(conn, "resident", None, "phone_not_found")
        return "unknown", None
    found = dict(row)
    if found["email_verified_at"] is None:
        return "not_confirmed", found
    current = conn.execute(text("SELECT id, unit_id FROM residents WHERE telegram_user_id = :t"),
                           {"t": telegram_user_id}).mappings().first()
    if found["resident_id"] is not None:
        mine = current is not None and current["id"] == found["resident_id"]
        return ("already", found) if mine else ("unknown", None)  # someone else's Telegram already holds this number
    unit_id = conn.execute(text("SELECT unit_id FROM resident_profiles WHERE id = :i"), {"i": found["id"]}).scalar_one()
    if current is not None:  # registered before by code: move that Telegram account to this unit and name
        conn.execute(text("UPDATE residents SET unit_id = :u, display_name = :n, telegram_chat_id = :c WHERE id = :r"),
                     {"u": unit_id, "n": found["full_name"], "c": chat_id, "r": current["id"]})
        resident_id = current["id"]
    else:
        resident_id = conn.execute(text(
            "INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id, display_name) "
            "VALUES (:u, :t, :c, :n) RETURNING id"),
            {"u": unit_id, "t": telegram_user_id, "c": chat_id, "n": found["full_name"]}).scalar_one()
    conn.execute(text("UPDATE resident_profiles SET resident_id = :r WHERE id = :i"), {"r": resident_id, "i": found["id"]})
    audit(conn, "resident", resident_id, "registered_by_phone", f"unit:{found['unit_no']}")
    return "linked", found


def move_out(conn: Connection, profile_id: int) -> None:
    """Ends the stay: no more bot access; tickets, bookings and fees stay with the unit."""
    resident_id = conn.execute(text("UPDATE resident_profiles SET moved_out_at = now(), token_hash = NULL "
                                    "WHERE id = :i RETURNING resident_id"), {"i": profile_id}).scalar()
    if resident_id is not None:
        conn.execute(text("UPDATE residents SET left_at = now(), telegram_user_id = -id, telegram_chat_id = -id "
                          "WHERE id = :r"), {"r": resident_id})
        conn.execute(text("UPDATE bookings SET status = 'cancelled' WHERE resident_id = :r "
                          "AND status IN ('requested', 'confirmed') AND starts_at > now()"), {"r": resident_id})
