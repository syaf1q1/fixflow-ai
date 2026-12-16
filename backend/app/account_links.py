"""One-time email links for website accounts (FR-20, FR-31).

- Invite or new email (admin): 48 hours. The person verifies the email and chooses a password.
- Forgot password: 30 minutes. The person chooses a new password.

Both open the same page (/verify-email) and the same API (POST /auth/verify-email).
Only a SHA-256 hash of each link is stored, and a new link cancels the account's older unused links.
"""

from sqlalchemy import Connection, text

from app.config import load_settings
from app.security.tokens import hash_link_token, new_link_token

INVITE_MINUTES = 48 * 60
RESET_MINUTES = 30


def new_account_link(conn: Connection, user_id: int, minutes: int, reset: bool = False) -> str:
    """Saves a new one-time link for this account and returns the full web address to email."""
    conn.execute(
        text("UPDATE email_verifications SET used_at = now() WHERE user_id = :u AND used_at IS NULL"), {"u": user_id}
    )
    token = new_link_token()
    conn.execute(
        text(
            "INSERT INTO email_verifications (user_id, token_hash, expires_at) "
            "VALUES (:u, :h, now() + make_interval(mins => :m))"
        ),
        {"u": user_id, "h": hash_link_token(token), "m": minutes},
    )
    page = f"{load_settings().web_base_url}/verify-email?token={token}"
    return page + "&reset=1" if reset else page
