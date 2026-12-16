"""Gives the demo accounts real email addresses in ONE inbox (FR-31), so "Forgot password" and the
new-job emails can be shown working.

Set DEMO_INBOX in .env to your own address, e.g. DEMO_INBOX=yourname@gmail.com. Gmail (and Outlook) deliver
"yourname+anything@gmail.com" to yourname@gmail.com, so every account gets its own address:
    admin@fixflow.test                  -> yourname+admin@gmail.com
    staff@fixflow.test                  -> yourname+staff@gmail.com
    plumbing@contractors.fixflow.test   -> yourname+plumbing@gmail.com   (and electrical, lift, cleaning, general)

Run from the backend folder, with the Anaconda environment active and the Docker database running:
    python -m app.demo_emails                 shows what would change (changes nothing)
    python -m app.demo_emails --apply         changes the emails
    python -m app.demo_emails --back --apply  puts the @fixflow.test emails back

Passwords, roles, companies, tickets and jobs stay the same. The address is read from .env, so it never goes
into Git. python -m app.seed uses the same addresses when DEMO_INBOX is set.
"""

import os
import re
import sys

from sqlalchemy import Connection, text

INBOX_PATTERN = re.compile(r"^([A-Za-z0-9._-]+)@([A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+)$")


def demo_inbox() -> str | None:
    """The DEMO_INBOX address from .env, lower case, or None when it is not set."""
    inbox = os.getenv("DEMO_INBOX", "").strip().lower()
    if not inbox:
        return None
    if not INBOX_PATTERN.match(inbox):
        sys.exit("DEMO_INBOX must be one plain address without '+', e.g. yourname@gmail.com.")
    return inbox


def inbox_address(original: str, inbox: str) -> str:
    """admin@fixflow.test + yourname@gmail.com -> yourname+admin@gmail.com"""
    tag = original.split("@")[0]
    name, domain = inbox.split("@")
    return f"{name}+{tag}@{domain}"


def plan(originals: list[str], inbox: str, back: bool = False) -> list[tuple[str, str]]:
    """(from, to) pairs. back=True turns the inbox addresses into the original @fixflow.test ones again."""
    pairs = [(original, inbox_address(original, inbox)) for original in originals]
    return [(new, old) for old, new in pairs] if back else pairs


def switch(conn: Connection, pairs: list[tuple[str, str]]) -> list[str]:
    """Changes each account that exists under the "from" address. Returns one line per account."""
    lines = []
    for old, new in pairs:
        old_exists = conn.execute(text("SELECT 1 FROM staff_users WHERE email = :e"), {"e": old}).first()
        new_exists = conn.execute(text("SELECT 1 FROM staff_users WHERE email = :e"), {"e": new}).first()
        if not old_exists:
            lines.append(f"  ok    {new} (already changed)" if new_exists else f"  skip  {old} (no such account)")
            continue
        if new_exists:
            lines.append(f"  skip  {old} ({new} is already used by another account)")
            continue
        conn.execute(text("UPDATE staff_users SET email = :n WHERE email = :o"), {"n": new, "o": old})
        lines.append(f"  done  {old} -> {new}")
    return lines


def main(argv: list[str]) -> None:
    from app.db import get_engine  # here, so the tests can import this file without a database
    from app.seed import demo_logins

    inbox = demo_inbox()
    if inbox is None:
        sys.exit("Set DEMO_INBOX=yourname@gmail.com in .env first (your own address, without '+').")
    pairs = plan(demo_logins(), inbox, back="--back" in argv)
    if "--apply" not in argv:
        print("Dry run, nothing changed. These accounts would get a new email:")
        for old, new in pairs:
            print(f"  {old} -> {new}")
        print("Run again with --apply to change them.")
        return
    with get_engine().begin() as conn:
        lines = switch(conn, pairs)
        conn.execute(
            text("INSERT INTO audit_log (actor_type, actor_id, action, target) VALUES ('system', NULL, :a, NULL)"),
            {"a": "demo_emails_back" if "--back" in argv else "demo_emails_inbox"},
        )
    print("\n".join(lines))


if __name__ == "__main__":
    main(sys.argv[1:])
