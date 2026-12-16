"""FR-34: the stats page. Staff and admin only; counts follow the period; closing times use the target hours.

Uses the Docker database (skipped if it is down). Stats count the whole database, so the API tests compare
"before" and "after" adding fake tickets. Fake residents, logins and a test company are removed afterwards.
"""

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.routers.stats import closing_times, per_day, percent
from app.security.passwords import hash_password

RESIDENT = 900000091  # fake Telegram user id
DOMAIN = "@test-stats.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Stats Test Paip Sdn Bhd"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


# ---------- the sums (no database) ----------

def test_closing_times_use_the_target_hours():
    rows = [
        (NOW, NOW + timedelta(minutes=30), "emergency"),  # target 1 h: on time
        (NOW, NOW + timedelta(hours=3), "emergency"),     # late
        (NOW, NOW + timedelta(hours=10), "normal"),       # target 72 h: on time
        (NOW, NOW + timedelta(hours=80), None),           # not sorted counts as normal: late
        (NOW, NOW + timedelta(hours=20), "normal"),
    ]
    assert closing_times(rows) == [
        {"urgency": "emergency", "target_hours": 1, "closed": 2, "median_hours": 1.8, "on_time": 1},
        {"urgency": "normal", "target_hours": 72, "closed": 3, "median_hours": 20.0, "on_time": 2},
    ]
    assert closing_times([]) == []


def test_every_day_is_shown_and_percent_handles_zero():
    days = per_day({date(2026, 12, 15): 4}, date(2026, 12, 14), date(2026, 12, 16))
    assert days == [{"day": "2026-12-14", "count": 0}, {"day": "2026-12-15", "count": 4},
                    {"day": "2026-12-16", "count": 0}]
    assert percent(1, 3) == 33 and percent(0, 0) is None


# ---------- the API ----------

def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    for table in ("complaint_events", "jobs", "ai_runs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def clients():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = 'B-16-04'"), {"t": RESIDENT})
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'plumbing') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for role in ("staff", "admin", "contractor"):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, true, :c)"),
                             {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role,
                              "c": company if role == "contractor" else None})
    except OperationalError:
        pytest.skip("Database not running")
    logged_in = {}
    for role in ("staff", "admin", "contractor"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        logged_in[role] = client
    logged_in["company"] = company
    yield logged_in
    with get_engine().begin() as conn:
        clean(conn)


def add_ticket(status, urgency="normal", kind="plumbing", route="staff", age_hours=2.0, closed_after=None):
    with get_engine().begin() as conn:
        return conn.execute(
            text("INSERT INTO complaints (resident_id, text, status, urgency, complaint_type, route, location, "
                 "created_at, closed_at) SELECT id, 'Stats test', :s, :u, :k, :r, 'common_area', "
                 "now() - make_interval(secs => :age), "
                 "now() - make_interval(secs => :age) + make_interval(secs => CAST(:after AS float)) "
                 "FROM residents WHERE telegram_user_id = :t RETURNING id"),
            {"s": status, "u": urgency, "k": kind, "r": route, "age": age_hours * 3600,
             "after": None if closed_after is None else closed_after * 3600, "t": RESIDENT},
        ).scalar_one()


def test_only_staff_and_admin_can_see_stats(clients):
    assert TestClient(app).get("/stats").status_code == 401
    assert clients["contractor"].get("/stats").status_code == 403
    assert clients["admin"].get("/stats", params={"days": 7}).status_code == 200
    assert clients["staff"].get("/stats", params={"days": 0}).status_code == 422
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE action = 'view_stats' AND target LIKE 'stats:%..%'")
                            ).scalar_one() >= 1


def count(rows, key):
    return next((row["count"] for row in rows if row["key"] == key), 0)


def test_new_tickets_change_the_counts(clients):
    staff = clients["staff"]
    before = staff.get("/stats", params={"days": 7}).json()
    add_ticket("open", "high", "plumbing")
    add_ticket("auto_replied", "low", "noise", route="auto_reply")
    closed = add_ticket("closed", "emergency", "lift", age_hours=5, closed_after=0.5)  # 30 min: on time
    add_ticket("closed", "emergency", "lift", age_hours=6, closed_after=4)  # 4 h: late
    add_ticket("open", age_hours=24 * 10)  # 10 days old: outside the 7-day period
    with get_engine().begin() as conn:
        conn.execute(text("INSERT INTO jobs (complaint_id, company_id, assigned_by, status, overdue_emailed_at) "
                          "SELECT :c, :co, id, 'verified', now() FROM staff_users WHERE email = :e"),
                     {"c": closed, "co": clients["company"], "e": "staff" + DOMAIN})
        conn.execute(text("INSERT INTO complaint_events (complaint_id, actor_type, event) "
                          "VALUES (:c, 'resident', 'feedback_fixed')"), {"c": closed})
        conn.execute(text("INSERT INTO ai_runs (complaint_id, step, model, cost_usd, duration_ms, ok) "
                          "VALUES (:c, 'classify', 'test-model', 0.0005, 3000, true), "
                          "(:c, 'draft', 'test-model', 0, 100, false)"), {"c": closed})
    after = staff.get("/stats", params={"days": 7}).json()

    assert after["tickets"]["received"] - before["tickets"]["received"] == 4
    assert after["tickets"]["auto_replied"] - before["tickets"]["auto_replied"] == 1
    assert after["tickets"]["still_open"] - before["tickets"]["still_open"] == 1
    assert count(after["by_type"], "lift") - count(before["by_type"], "lift") == 2
    assert count(after["by_route"], "auto_reply") - count(before["by_route"], "auto_reply") == 1
    assert count(after["by_block"], "B") - count(before["by_block"], "B") == 4
    assert count(after["by_source"], "telegram") - count(before["by_source"], "telegram") == 4
    assert after["closing"]["closed"] - before["closing"]["closed"] == 2
    assert after["closing"]["on_time"] - before["closing"]["on_time"] == 1
    assert after["feedback"]["fixed"] - before["feedback"]["fixed"] == 1
    assert after["ai"]["calls"] - before["ai"]["calls"] == 2 and after["ai"]["failed"] - before["ai"]["failed"] == 1
    assert round(after["ai"]["cost_usd"] - before["ai"]["cost_usd"], 4) == 0.0005
    assert isinstance(after["ai"]["avg_seconds"], float)
    mine = next(row for row in after["contractors"] if row["company"] == COMPANY)
    assert mine == {"company": COMPANY, "trade": "plumbing", "jobs": 1, "finished": 1, "open": 0, "cancelled": 0,
                    "late": 1}
    assert len(after["per_day"]) == 7 and after["per_day"][-1]["day"] == after["to"]
    assert sum(day["count"] for day in after["per_day"]) == after["tickets"]["received"]


def test_no_resident_details_in_stats(clients):
    add_ticket("open")
    body = clients["staff"].get("/stats").text
    assert "B-16-04" not in body and str(RESIDENT) not in body and "Stats test" not in body
