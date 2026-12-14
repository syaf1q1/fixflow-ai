"""Creates (or removes) the fake users of the load test.

    python load_test/test_data.py           # 500 residents (Telegram ids 950000001-950000500) + 1 staff login
    python load_test/test_data.py --clean   # remove them and everything they made (tickets, audit rows)

Run from the fixflow folder with the fixflow environment. Only touches these load-test users, never real ones.
The staff login is load-staff@load-test.fixflow.test with the password in SEED_DEMO_PASSWORD (.env).
"""

import os

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402

FIRST, COUNT = 950000001, 500
IDS = {"first": FIRST, "last": FIRST + COUNT - 1, "staff": "load-staff@load-test.fixflow.test"}
STAFF = "SELECT id FROM staff_users WHERE email = :staff"
MINE = "SELECT id FROM residents WHERE telegram_user_id BETWEEN :first AND :last"
TICKETS = f"SELECT id FROM complaints WHERE resident_id IN ({MINE})"


def clean() -> None:
    with get_engine().begin() as conn:
        tickets = conn.execute(text(f"SELECT count(*) FROM ({TICKETS}) x"), IDS).scalar_one()
        for table in ("complaint_events", "jobs", "ai_runs"):
            conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({TICKETS})"), IDS)
        conn.execute(text(f"DELETE FROM audit_log WHERE (actor_type = 'resident' AND actor_id IN ({MINE})) "
                          f"OR (actor_type = 'staff' AND actor_id IN ({STAFF})) "
                          f"OR target IN (SELECT 'complaint:' || id FROM ({TICKETS}) x)"), IDS)
        conn.execute(text("DELETE FROM staff_users WHERE email = :staff"), IDS)
        conn.execute(text(f"DELETE FROM complaints WHERE id IN ({TICKETS})"), IDS)
        removed = conn.execute(text("DELETE FROM residents WHERE telegram_user_id BETWEEN :first AND :last"),
                               IDS).rowcount
    print(f"Removed {removed} load-test residents and {tickets} load-test tickets.")


def create() -> None:
    password = os.getenv("SEED_DEMO_PASSWORD", "")
    if not password:
        sys.exit("Set SEED_DEMO_PASSWORD in .env first.")
    clean()
    with get_engine().begin() as conn:
        conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                          "VALUES (:staff, :p, 'staff', true)"), {**IDS, "p": hash_password(password)})
        units = conn.execute(text("SELECT id FROM units ORDER BY id")).scalars().all()
        conn.execute(
            text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) VALUES (:u, :t, :t)"),
            [{"u": units[i % len(units)], "t": FIRST + i} for i in range(COUNT)],
        )
    print(f"Created {COUNT} load-test residents (Telegram ids {IDS['first']}-{IDS['last']}) and {IDS['staff']}.")


if __name__ == "__main__":
    clean() if "--clean" in sys.argv else create()
