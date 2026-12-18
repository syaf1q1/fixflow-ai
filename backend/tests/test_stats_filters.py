"""Improvement guide, Phase 1 item 2 (FR-36): Stats filters, date ranges and the CSV export.

The guide's test: filter for December, Block A, Electrical and High. The CSV must include results beyond page one
and its count must match the dashboard total. Stats count the whole database, so the other checks compare counts
with and without the fake tickets or use filters only they match. Fake resident, logins, company and tickets are
removed afterwards (Docker database; skipped if it is down).
"""

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.routers.stats import _cell
from app.security.passwords import hash_password

RESIDENT_A, RESIDENT_B = 900000121, 900000122  # fake Telegram user ids, Block A and Block B
UNITS = {RESIDENT_A: "A-18-05", RESIDENT_B: "B-18-05"}
DOMAIN = "@test-stats-filters.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Filter Test Elektrik Sdn Bhd"
DECEMBER = {"date_from": "2026-12-01", "date_to": "2026-12-31"}
GUIDE = {**DECEMBER, "block": "A", "type": "electrical", "urgency": "high"}


def clean(conn):
    ids = {"a": RESIDENT_A, "b": RESIDENT_B}
    mine = ("SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id IN (:a, :b)")
    for table in ("complaint_events", "jobs", "ai_runs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine})"), ids)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), ids)
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b)"), ids)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


def add(resident, kind="electrical", urgency="high", status="open", created=None, closed=None):
    with get_engine().begin() as conn:
        return conn.execute(text(
            "INSERT INTO complaints (resident_id, text, status, urgency, complaint_type, route, location, created_at, "
            "closed_at) SELECT id, 'Filter test', :s, :u, :k, 'staff', 'common_area', :created, :closed "
            "FROM residents WHERE telegram_user_id = :t RETURNING id"),
            {"s": status, "u": urgency, "k": kind, "created": created or datetime.now(UTC), "closed": closed,
             "t": resident}).scalar_one()


@pytest.fixture
def clients():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            for resident, unit in UNITS.items():
                conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                                  "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": resident, "u": unit})
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'electrical') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for role in ("staff", "contractor"):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, true, :c)"),
                             {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role,
                              "c": company if role == "contractor" else None})
    except OperationalError:
        pytest.skip("Database not running")
    out = {"company": company}
    for role in ("staff", "contractor"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        out[role] = client
    yield out
    with get_engine().begin() as conn:
        clean(conn)


def export(client, **query):
    response = client.get("/stats/export.csv", params=query)
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    lines = list(csv.reader(io.StringIO(response.text.lstrip("﻿"))))
    header = lines.index(["Ticket", "Reported (Malaysia time)", "Block", "Type", "Urgency", "Status", "Route",
                          "Channel", "Contractor", "Closed (Malaysia time)", "Hours to close", "Within target",
                          "Resident feedback", "Times reopened"])
    return lines[:header], [dict(zip(lines[header], row, strict=True)) for row in lines[header + 1:]]


def test_guide_december_block_a_electrical_high(clients):
    staff = clients["staff"]
    mine = [add(RESIDENT_A, created=datetime(2026, 12, 1, 2, tzinfo=UTC) + timedelta(hours=n)) for n in range(30)]
    other = [add(RESIDENT_B), add(RESIDENT_A, kind="plumbing"), add(RESIDENT_A, urgency="low"),
             add(RESIDENT_A, created=datetime(2026, 11, 30, 10, tzinfo=UTC))]  # Block B, plumbing, low, November
    page = staff.get("/stats", params=GUIDE).json()
    head, rows = export(staff, **GUIDE)
    assert len(rows) == page["tickets"]["received"] >= 30 > 25  # more than one page of the ticket list
    tickets = {row["Ticket"] for row in rows}
    assert {f"FF-{i:06d}" for i in mine} <= tickets and not {f"FF-{i:06d}" for i in other} & tickets
    assert all((r["Block"], r["Type"], r["Urgency"]) == ("A", "electrical", "high") for r in rows)
    assert all(r["Reported (Malaysia time)"].startswith("2026-12") for r in rows)
    assert head[1] == ["From", "2026-12-01", "To", "2026-12-31"]
    assert head[2] == ["Filters", "Block A; Type: electrical; Urgency: high"] and head[3] == ["Tickets", str(len(rows))]
    assert page["filters"] == ["Block A", "Type: electrical", "Urgency: high"] and page["days"] == 31
    assert sum(day["count"] for day in page["per_day"]) == page["tickets"]["received"]


def test_filters_reach_every_section(clients):
    staff, company = clients["staff"], clients["company"]
    base = {"block": "B", "type": "lift", "urgency": "emergency", "days": 7}  # only our fake tickets match
    before = staff.get("/stats", params=base).json()
    assert before["tickets"]["received"] == 0
    reported = datetime.now(UTC) - timedelta(hours=3)
    done = add(RESIDENT_B, kind="lift", urgency="emergency", status="closed", created=reported,
               closed=reported + timedelta(minutes=30))
    add(RESIDENT_B, kind="lift", urgency="emergency")
    with get_engine().begin() as conn:
        conn.execute(text("INSERT INTO complaint_events (complaint_id, actor_type, event) "
                          "VALUES (:c, 'resident', 'feedback_fixed')"), {"c": done})
        conn.execute(text("INSERT INTO jobs (complaint_id, company_id, assigned_by, status) "
                          "SELECT :c, :co, id, 'verified' FROM staff_users WHERE email = :e"),
                     {"c": done, "co": company, "e": "staff" + DOMAIN})
        conn.execute(text("INSERT INTO ai_runs (complaint_id, step, model, cost_usd, duration_ms, ok) "
                          "VALUES (:c, 'classify', 'test-model', 0.001, 2000, true)"), {"c": done})
    after = staff.get("/stats", params=base).json()
    assert after["tickets"]["received"] == 2 and after["tickets"]["still_open"] == 1
    assert after["closing"]["closed"] == 1 and after["closing"]["on_time"] == 1  # 30 min, target 1 h
    assert after["feedback"]["fixed"] == 1 and after["ai"]["calls"] == 1 and after["ai"]["other_cost_usd"] is None
    assert [c["company"] for c in after["contractors"]] == [COMPANY]
    # Contractor and status filters
    by_company = staff.get("/stats", params={**base, "company": company}).json()
    assert by_company["tickets"]["received"] == 1 and by_company["filters"][-1] == f"Contractor: {COMPANY}"
    assert staff.get("/stats", params={**base, "status": "closed"}).json()["tickets"]["received"] == 1
    _, rows = export(staff, **base, company=company)
    assert [r["Ticket"] for r in rows] == [f"FF-{done:06d}"]
    assert rows[0]["Contractor"] == COMPANY and rows[0]["Within target"] == "yes" and rows[0]["Hours to close"] == "0.5"


def test_closing_counts_by_closing_date(clients):
    staff = clients["staff"]
    query = {"block": "B", "type": "noise", "urgency": "low", **DECEMBER}
    add(RESIDENT_B, kind="noise", urgency="low", status="closed", created=datetime(2026, 11, 20, tzinfo=UTC),
        closed=datetime(2026, 12, 2, tzinfo=UTC))  # reported in November, closed in December
    page = staff.get("/stats", params=query).json()
    assert page["tickets"]["received"] == 0 and page["closing"]["closed"] == 1 and page["closing"]["on_time"] == 0


def test_dates_are_checked_and_only_staff_can_export(clients):
    staff = clients["staff"]
    assert staff.get("/stats", params={"date_from": "2026-12-10", "date_to": "2026-12-01"}).status_code == 422
    assert staff.get("/stats", params={"date_from": "2025-01-01", "date_to": "2026-12-31"}).status_code == 422
    assert staff.get("/stats", params={"block": "AB"}).status_code == 422  # one letter only
    assert clients["contractor"].get("/stats/export.csv").status_code == 403
    assert TestClient(app).get("/stats/export.csv").status_code == 401


def test_csv_has_no_resident_details_and_is_audited(clients):
    staff = clients["staff"]
    add(RESIDENT_A)
    response = staff.get("/stats/export.csv", params={"block": "A", "days": 1})
    for private in ("A-18-05", "Filter test", str(RESIDENT_A)):  # unit, complaint text, Telegram id
        assert private not in response.text
    assert 'filename="hunione-tickets-' in response.headers["content-disposition"]
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log a JOIN staff_users s ON s.id = a.actor_id "
                                 "WHERE a.action = 'export_stats' AND s.email = :e"),
                            {"e": "staff" + DOMAIN}).scalar_one() == 1


def test_a_spreadsheet_never_runs_a_cell():
    assert _cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _cell("+60") == "'+60" and _cell("@x") == "'@x"
    assert _cell("Block A") == "Block A" and _cell(None) == "" and _cell(3) == "3"
