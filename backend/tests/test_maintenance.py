"""Improvement guide item 8 (FR-39): scheduled preventive maintenance.

Guide test: schedule a weekly pool job, run the scheduler twice and confirm it makes ONE job for that date. Complete
and verify the work, then check the service history and the next visit.
Uses the Docker database (skipped if down). Logins, company, assets and visits are removed afterwards; emails are
never sent (conftest stubs them).
"""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import maintenance
from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

DOMAIN = "@test-maintenance.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Maintenance Test Pool Sdn Bhd"


def clean(conn):
    assets = "SELECT id FROM assets WHERE company_id IN (SELECT id FROM contractor_companies WHERE name = :n)"
    tickets = f"SELECT complaint_id FROM maintenance_visits WHERE asset_id IN ({assets})"
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({tickets})"), {"n": COMPANY})
    conn.execute(text(f"DELETE FROM jobs WHERE complaint_id IN ({tickets})"), {"n": COMPANY})
    ids = conn.execute(text(tickets), {"n": COMPANY}).scalars().all()
    conn.execute(text(f"DELETE FROM maintenance_visits WHERE asset_id IN ({assets})"), {"n": COMPANY})
    conn.execute(text("DELETE FROM complaints WHERE id = ANY(:ids)"), {"ids": list(ids)})
    conn.execute(text(f"DELETE FROM assets WHERE id IN ({assets})"), {"n": COMPANY})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def world():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'general') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for role in ("staff", "contractor"):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, true, :c)"),
                             {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role,
                              "c": company if role == "contractor" else None})
    except OperationalError:
        pytest.skip("Database not running")
    clients = {}
    for role in ("staff", "contractor"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        clients[role] = client
    yield {**clients, "company": company}
    with get_engine().begin() as conn:
        clean(conn)


def pool(world, first=None):
    first = first or maintenance.today() + timedelta(days=1)
    answer = world["staff"].post("/maintenance/assets", json={
        "name": "Swimming pool maintenance", "location": "Level 5 pool deck", "category": "pool",
        "company_id": world["company"], "checklist": "Test pH and chlorine\nClean skimmer baskets",
        "interval_days": 7, "next_due": first.isoformat()})
    assert answer.status_code == 200
    return answer.json()["id"]


def test_guide_weekly_pool_job(world):
    staff, contractor = world["staff"], world["contractor"]
    asset = pool(world)
    visit_day = maintenance.today() + timedelta(days=1)
    assert maintenance.run_schedule(on=visit_day - timedelta(days=1), only=[asset]) == 0  # not due yet
    assert maintenance.run_schedule(on=visit_day, only=[asset]) == 1
    assert maintenance.run_schedule(on=visit_day, only=[asset]) == 0  # run twice: still ONE visit for that date
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM maintenance_visits WHERE asset_id = :a"), {"a": asset}).scalar() == 1
    # The contractor sees a normal job with the checklist, and does it.
    (job,) = contractor.get("/jobs").json()
    assert "Test pH and chlorine" in job["job_note"] and job["where"] == "Common area (see the job note)"
    for step in ("accepted", "in_progress"):
        assert contractor.post(f"/jobs/{job['id']}/status", json={"status": step}).status_code == 200
    assert contractor.post(f"/jobs/{job['id']}/status",
                           json={"status": "done", "note": "pH 7.4, chlorine topped up"}).status_code == 200
    history = staff.get(f"/maintenance/assets/{asset}/history").json()
    (visit,) = history["visits"]
    assert visit["due_date"] == visit_day.isoformat() and visit["status"] == "done"
    assert staff.post(f"/complaints/{visit['id']}/close").status_code == 200  # staff verify
    history = staff.get(f"/maintenance/assets/{asset}/history").json()
    (visit,) = history["visits"]
    assert visit["status"] == "closed" and visit["service_note"] == "pH 7.4, chlorine topped up"
    assert visit["late"] is False and visit["missed"] is False
    assert history["next_due"] == (visit_day + timedelta(days=7)).isoformat()
    ticket = staff.get(f"/complaints/{visit['id']}").json()
    assert ticket["source"] == "schedule" and ticket["ai"]["type"] == "facilities"


def test_a_visit_never_done_is_missed_and_a_long_break_makes_one_visit(world):
    asset = pool(world)
    first = maintenance.today() + timedelta(days=1)
    assert maintenance.run_schedule(on=first, only=[asset]) == 1
    # Three weeks later the first visit is still open: one new visit (not three), and the old one is missed.
    assert maintenance.run_schedule(on=first + timedelta(days=21), only=[asset]) == 1
    visits = world["staff"].get(f"/maintenance/assets/{asset}/history").json()["visits"]
    assert [v["missed"] for v in visits] == [False, True]
    assets = {a["id"]: a for a in world["staff"].get("/maintenance/assets").json()}
    assert assets[asset]["next_due"] == (first + timedelta(days=28)).isoformat() and assets[asset]["visits"] == 2


def test_paused_assets_make_no_visits_and_input_is_checked(world):
    staff = world["staff"]
    asset = pool(world)
    assert staff.post(f"/maintenance/assets/{asset}/active", json={"active": False}).json()["active"] is False
    assert maintenance.run_schedule(on=maintenance.today() + timedelta(days=30), only=[asset]) == 0
    past = (maintenance.today() - timedelta(days=1)).isoformat()
    body = {"name": "Lift servicing", "location": "Block A", "category": "lift", "company_id": world["company"],
            "checklist": "Inspect doors", "interval_days": 30, "next_due": past}
    assert staff.post("/maintenance/assets", json=body).status_code == 422  # first visit in the past
    assert staff.post("/maintenance/assets", json={**body, "next_due": maintenance.today().isoformat(),
                                                   "interval_days": 0}).status_code == 422
    assert staff.post("/maintenance/assets", json={**body, "category": "spa"}).status_code == 422
    assert world["contractor"].get("/maintenance/assets").status_code == 403
    assert TestClient(app).post("/maintenance/run").status_code == 401
    assert staff.get("/maintenance/assets/999999/history").status_code == 404
