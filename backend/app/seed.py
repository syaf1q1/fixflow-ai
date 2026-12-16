"""Fills the database with mock data for the demo (Day 1). Safe to run more than once.

Run from the backend folder, with the Anaconda environment active and the Docker database running:
    python -m app.seed

What it adds:
- 200 units: blocks A and B, floors 1-20, units 01-05 (e.g. A-12-03)
- a one-time registration code for every unit without a valid one. The plain codes are written ONLY to
  data/registration_codes.local.csv (ignored by Git), like the printed slips the office hands to owners.
- the JMB contractor panel from data/contractor_panel.csv
- test website accounts (already verified), all with the password in SEED_DEMO_PASSWORD from .env:
    admin@fixflow.test (admin), staff@fixflow.test (staff), and one contractor login per panel company.
  With DEMO_INBOX set in .env they use your own inbox instead, e.g. yourname+admin@gmail.com (app/demo_emails.py).
"""

import csv
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Connection, text

from app.db import get_engine
from app.demo_emails import demo_inbox, inbox_address, plan, switch
from app.security.codes import hash_code, new_code
from app.security.passwords import hash_password, password_problem

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CODES_FILE = DATA_DIR / "registration_codes.local.csv"
BLOCKS = ("A", "B")
FLOORS = range(1, 21)
UNITS_PER_FLOOR = 5
CODE_DAYS = 30
STAFF_ACCOUNTS = (("admin@fixflow.test", "admin"), ("staff@fixflow.test", "staff"))


def seed_units(conn: Connection) -> int:
    rows = [
        {"unit_no": f"{block}-{floor:02d}-{unit:02d}", "block": block}
        for block in BLOCKS
        for floor in FLOORS
        for unit in range(1, UNITS_PER_FLOOR + 1)
    ]
    conn.execute(
        text("INSERT INTO units (unit_no, block) VALUES (:unit_no, :block) ON CONFLICT (unit_no) DO NOTHING"), rows
    )
    return conn.execute(text("SELECT count(*) FROM units")).scalar_one()


def seed_codes(conn: Connection) -> int:
    """New code only for units that have no unused, unexpired code. Returns how many were made."""
    units = conn.execute(
        text(
            "SELECT u.id, u.unit_no FROM units u WHERE NOT EXISTS ("
            "  SELECT 1 FROM registration_codes r"
            "  WHERE r.unit_id = u.id AND r.used_at IS NULL AND r.expires_at > now()"
            ") ORDER BY u.unit_no"
        )
    ).all()
    if not units:
        return 0
    expires = datetime.now(UTC) + timedelta(days=CODE_DAYS)
    slips = []
    for unit_id, unit_no in units:
        code = new_code()
        conn.execute(
            text("INSERT INTO registration_codes (unit_id, code_hash, expires_at) VALUES (:u, :h, :e)"),
            {"u": unit_id, "h": hash_code(code), "e": expires},
        )
        slips.append((unit_no, code, expires.date().isoformat()))
    new_file = not CODES_FILE.exists()
    with CODES_FILE.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["unit_no", "code", "expires"])
        writer.writerows(slips)
    return len(slips)


def seed_companies(conn: Connection) -> list[dict[str, str]]:
    companies = read_panel()
    for company in companies:
        conn.execute(
            text(
                "INSERT INTO contractor_companies (name, trade, active) VALUES (:name, :trade, :active) "
                "ON CONFLICT (name) DO UPDATE SET trade = EXCLUDED.trade, active = EXCLUDED.active"
            ),
            {"name": company["name"], "trade": company["trade"], "active": company["active"].lower() == "true"},
        )
    return companies


def read_panel() -> list[dict[str, str]]:
    with (DATA_DIR / "contractor_panel.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def demo_logins() -> list[str]:
    """The original test account emails (@fixflow.test), admin and staff first."""
    return [email for email, _ in STAFF_ACCOUNTS] + [c["login_email"] for c in read_panel()]


def seed_accounts(conn: Connection, companies: list[dict[str, str]], password: str) -> int:
    """Test accounts are reset on every run: verified, unlocked, password from SEED_DEMO_PASSWORD."""
    accounts = [(email, role, None) for email, role in STAFF_ACCOUNTS]
    accounts += [(c["login_email"], "contractor", c["name"]) for c in companies]
    inbox = demo_inbox()
    if inbox:  # move existing @fixflow.test accounts first, so the seed never makes a second copy of them
        switch(conn, plan([email for email, _, _ in accounts], inbox))
        accounts = [(inbox_address(email, inbox), role, company) for email, role, company in accounts]
    for email, role, company_name in accounts:
        company_id = None
        if company_name:
            company_id = conn.execute(
                text("SELECT id FROM contractor_companies WHERE name = :n"), {"n": company_name}
            ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO staff_users (email, password_hash, role, company_id, email_verified) "
                "VALUES (:e, :p, :r, :c, true) "
                "ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role, "
                "company_id = EXCLUDED.company_id, email_verified = true, failed_logins = 0, locked_until = NULL"
            ),
            {"e": email, "p": hash_password(password), "r": role, "c": company_id},
        )
    return len(accounts)


def main() -> None:
    password = os.getenv("SEED_DEMO_PASSWORD", "")
    problem = password_problem(password) if password else "It is empty."
    if problem:
        sys.exit(f"Set SEED_DEMO_PASSWORD in .env first (the test accounts' password). {problem}")
    with get_engine().begin() as conn:  # one transaction: all or nothing
        units = seed_units(conn)
        codes = seed_codes(conn)
        companies = seed_companies(conn)
        accounts = seed_accounts(conn, companies, password)
    print(f"Units: {units}")
    print(f"New registration codes: {codes}" + (f" (written to {CODES_FILE})" if codes else ""))
    print(f"Contractor panel companies: {len(companies)}")
    where = " in DEMO_INBOX" if demo_inbox() else ""
    print(f"Test accounts{where} (verified, password = SEED_DEMO_PASSWORD): {accounts}")


if __name__ == "__main__":
    main()
