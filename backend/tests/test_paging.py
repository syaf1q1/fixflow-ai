"""Improvement guide, Phase 1 item 1: server-side pages (app/paging.py) for tickets, jobs, accounts, renovations
and the audit log.

The guide's test: 201 demo tickets with the OLDEST one still open as an emergency. It must be first on page 1,
and every matching ticket must appear exactly once across the pages. Before this change the list took the newest
200 tickets and only then sorted them, so that emergency was not shown at all.

Uses the Docker database (skipped if it is down). The demo tickets all contain "Paging test", so the search filter
keeps the real tickets out of the counts. Fake resident, logins, company and tickets are removed afterwards.
"""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password
from app.sla import queue_sort_key

RESIDENT = 900000101  # fake Telegram user id
DOMAIN = "@test-paging.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Paging Test Elektrik Sdn Bhd"
WORDS = "Paging test"


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    for table in ("complaint_events", "jobs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM property_access WHERE staff_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def world():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = 'B-19-05'"), {"t": RESIDENT})
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'electrical') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for role in ("staff", "admin", "contractor"):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, true, :c)"),
                             {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role,
                              "c": company if role == "contractor" else None})
            # staff and the JMB admin work in Residensi; the test company serves it (an admin sees only their property)
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) SELECT id, 1 FROM staff_users "
                              "WHERE email IN (:s, :a)"), {"s": "staff" + DOMAIN, "a": "admin" + DOMAIN})
            conn.execute(text("INSERT INTO company_properties (company_id, property_id) VALUES (:c, 1)"), {"c": company})
            # 200 normal tickets reported in the last 200 minutes, one every minute (newest first)...
            conn.execute(text(
                "INSERT INTO complaints (resident_id, text, status, urgency, complaint_type, route, location, created_at) "
                "SELECT r.id, :w || ' ' || n, 'open', 'normal', 'electrical', 'staff', 'common_area', "
                "now() - make_interval(mins => n) FROM residents r, generate_series(1, 200) n "
                "WHERE r.telegram_user_id = :t"), {"w": WORDS, "t": RESIDENT})
            # ...and the OLDEST ticket, 30 days old, is still an open emergency.
            emergency = conn.execute(text(
                "INSERT INTO complaints (resident_id, text, status, urgency, complaint_type, route, location, created_at) "
                "SELECT id, :w || ' lift trapped', 'open', 'emergency', 'lift', 'staff', 'common_area', "
                "now() - interval '30 days' FROM residents WHERE telegram_user_id = :t RETURNING id"),
                {"w": WORDS, "t": RESIDENT}).scalar_one()
    except OperationalError:
        pytest.skip("Database not running")
    clients = {}
    for role in ("staff", "admin", "contractor"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        clients[role] = client
    yield {**clients, "emergency": emergency, "company": company}
    with get_engine().begin() as conn:
        clean(conn)


def page(client, n, size=25, **query):
    response = client.get("/complaints", params={"q": WORDS, "page": n, "page_size": size, **query})
    assert response.status_code == 200
    return response.json()


def test_the_oldest_open_emergency_is_first_on_page_one(world):
    first = page(world["staff"], 1)
    assert first["total"] == 201 and first["page"] == 1 and first["page_size"] == 25 and len(first["items"]) == 25
    assert first["items"][0]["id"] == world["emergency"]
    # Without ?page the list keeps its old shape (up to 200 rows) but is sorted by the server: the emergency is in it.
    plain = world["staff"].get("/complaints", params={"q": WORDS}).json()
    assert isinstance(plain, list) and len(plain) == 200 and plain[0]["id"] == world["emergency"]


def test_every_ticket_appears_exactly_once_in_queue_order(world):
    seen = []
    for n in range(1, 10):  # 201 tickets / 25 per page = 9 pages
        seen += page(world["staff"], n)["items"]
    assert len(seen) == 201 and len({row["id"] for row in seen}) == 201
    # The database's order is the same as app/sla.py's queue_sort_key, with the ticket id breaking ties.
    with get_engine().connect() as conn:
        rows = conn.execute(text("SELECT id, created_at, urgency, status, sla_due_at FROM complaints "
                                 "WHERE id = ANY(:ids)"), {"ids": [row["id"] for row in seen]}).all()
    now = datetime.now(UTC)
    expected = sorted(rows, key=lambda r: (*queue_sort_key(r.created_at, r.urgency, r.status, now, r.sla_due_at), r.id))
    assert [row["id"] for row in seen] == [r.id for r in expected]


def test_a_page_past_the_end_still_reports_the_total(world):
    past = page(world["staff"], 50)
    assert past["items"] == [] and past["total"] == 201
    assert world["staff"].get("/complaints", params={"page": 0}).status_code == 422
    assert world["staff"].get("/complaints", params={"page": 1, "page_size": 101}).status_code == 422


def test_board_columns_and_the_overdue_and_today_shortcuts(world):
    staff, emergency = world["staff"], world["emergency"]
    with get_engine().begin() as conn:
        ids = conn.execute(text("SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id "
                                "WHERE r.telegram_user_id = :t AND c.id <> :e ORDER BY c.id LIMIT 3"),
                           {"t": RESIDENT, "e": emergency}).scalars().all()
        conn.execute(text("UPDATE complaints SET status = 'waiting_approval', route = 'approval' WHERE id = :c"), {"c": ids[0]})
        conn.execute(text("UPDATE complaints SET status = 'in_progress' WHERE id = :c"), {"c": ids[1]})
        conn.execute(text("UPDATE complaints SET status = 'closed', closed_at = now() WHERE id = :c"), {"c": ids[2]})
    assert [r["id"] for r in page(staff, 1, tab="active", column="approval")["items"]] == [ids[0]]
    assert [r["id"] for r in page(staff, 1, tab="active", column="progress")["items"]] == [ids[1]]
    open_column = page(staff, 1, tab="active", column="open")
    assert open_column["total"] == 198 and open_column["items"][0]["id"] == emergency
    assert [r["id"] for r in page(staff, 1, tab="closed")["items"]] == [ids[2]]
    assert [r["id"] for r in page(staff, 1, extra="overdue")["items"]] == [emergency]  # 30 days old
    assert page(staff, 1, extra="today")["total"] >= 190  # minutes old (a few may be yesterday just after midnight)


def test_jobs_accounts_renovations_and_audit_have_pages(world):
    staff, admin, contractor = world["staff"], world["admin"], world["contractor"]
    with get_engine().begin() as conn:
        tickets = conn.execute(text("SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id "
                                    "WHERE r.telegram_user_id = :t ORDER BY c.id LIMIT 3"), {"t": RESIDENT}).scalars().all()
        for ticket, status in zip(tickets, ("assigned", "in_progress", "verified"), strict=True):
            conn.execute(text("INSERT INTO jobs (complaint_id, company_id, assigned_by, status) "
                              "SELECT :c, :co, id, :s FROM staff_users WHERE email = :e"),
                         {"c": ticket, "co": world["company"], "s": status, "e": "staff" + DOMAIN})
    open_jobs = contractor.get("/jobs", params={"state": "open", "page": 1, "page_size": 1}).json()
    assert open_jobs["total"] == 2 and len(open_jobs["items"]) == 1
    finished = contractor.get("/jobs", params={"state": "finished", "page": 1}).json()
    assert finished["total"] == 1 and finished["items"][0]["status"] == "verified"
    assert len(contractor.get("/jobs").json()) == 3  # no ?page: the plain list as before

    accounts = admin.get("/users", params={"page": 1, "page_size": 2}).json()
    assert accounts["total"] >= 3 and len(accounts["items"]) == 2 and "total_count" not in accounts["items"][0]
    audit = admin.get("/audit", params={"page": 2, "page_size": 5}).json()
    assert audit["page"] == 2 and len(audit["items"]) == 5 and "total_count" not in audit["items"][0]
    renovations = staff.get("/renovations", params={"page": 1, "page_size": 10}).json()
    assert set(renovations) == {"items", "total", "page", "page_size"}
    assert staff.get("/users", params={"page": 1}).status_code == 403  # pages never widen who can see a list
