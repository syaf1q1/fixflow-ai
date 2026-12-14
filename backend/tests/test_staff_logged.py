"""Day 7: staff log a complaint that came by phone, at the counter or from the guardhouse.

For when a resident cannot use Telegram (no signal in a lift, no internet, the bot is down). The ticket goes through
the same AI workflow and code rules, is not linked to any Telegram account, and the bot never messages anyone about it.
Uses the Docker database (skipped if it is down). Test logins and tickets are removed afterwards.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.ai import workflow
from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.routers import jobs as jobs_router
from app.security.passwords import hash_password

DOMAIN = "@test-logged.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Logged Test Lift Sdn Bhd"


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN staff_users s ON s.id = c.logged_by WHERE s.email LIKE :d"
    d = {"d": "%" + DOMAIN}
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM jobs WHERE complaint_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM ai_runs WHERE complaint_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), d)
    conn.execute(text("DELETE FROM audit_log WHERE actor_id IN (SELECT id FROM staff_users WHERE email LIKE :d) "
                      "AND actor_type IN ('staff', 'contractor')"), d)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), d)
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def db(monkeypatch):
    calls = []
    monkeypatch.setattr(complaints_router, "process_complaint", lambda *args: calls.append(args))  # no real AI
    sent = []

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))

    monkeypatch.setattr(complaints_router, "send_message", fake_send)
    monkeypatch.setattr(jobs_router, "send_message", fake_send)
    try:
        with get_engine().begin() as conn:
            clean(conn)
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'lift') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for role, company_id in (("staff", None), ("contractor", company)):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, true, :c)"),
                             {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role, "c": company_id})
    except OperationalError:
        pytest.skip("Database not running")
    yield {"ai": calls, "sent": sent, "company": company}
    with get_engine().begin() as conn:
        clean(conn)


def login(role):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def test_staff_log_a_phone_complaint_and_it_is_sorted_like_any_other(db):
    staff = login("staff")
    response = staff.post("/complaints", json={"source": "phone", "unit": " a-12-03 ",
                                               "text": "Lif Blok A rosak, tak boleh naik"})
    assert response.status_code == 201
    body = response.json()
    assert body["ticket"].startswith("FF-") and body["emergency"] is False
    assert db["ai"] == [(body["id"], "Lif Blok A rosak, tak boleh naik", True)]  # same AI workflow, after the answer
    with get_engine().connect() as conn:
        row = conn.execute(text("SELECT resident_id, source, status FROM complaints WHERE id = :c"),
                           {"c": body["id"]}).one()
    assert row.resident_id is None and row.source == "phone" and row.status == "new"
    page = staff.get(f"/complaints/{body['id']}").json()
    assert page["unit"] == "A-12-03" and page["source"] == "phone" and page["can_message"] is False
    assert page["logged_by"] == "staff" + DOMAIN
    assert page["timeline"][0]["by"] == "staff" + DOMAIN
    assert page["timeline"][0]["detail"] == "Logged by staff: Phone call"
    listed = [r for r in staff.get("/complaints").json() if r["id"] == body["id"]]
    assert listed[0]["unit"] == "A-12-03" and listed[0]["source"] == "phone"


def test_common_area_report_needs_no_unit_and_an_emergency_is_flagged(db):
    staff = login("staff")
    response = staff.post("/complaints", json={"source": "guardhouse", "text": "Ada orang terperangkap dalam lift Blok B"})
    assert response.status_code == 201 and response.json()["emergency"] is True
    assert staff.get(f"/complaints/{response.json()['id']}").json()["unit"] is None


@pytest.mark.parametrize("body", [
    {"source": "phone", "unit": "A-12-3", "text": "x"},            # wrong unit format
    {"source": "phone", "unit": "A-99-01", "text": "x"},           # no such unit
    {"source": "phone", "text": "   "},                            # blank
    {"source": "phone", "text": "x" * 2001},                       # too long (NFR-03)
    {"source": "telegram", "text": "x"},                           # only the bot makes Telegram tickets
    {"source": "email", "text": "x"},
])
def test_bad_input_is_refused(db, body):
    assert login("staff").post("/complaints", json=body).status_code == 422


def test_only_staff_can_log_complaints(db):
    assert TestClient(app).post("/complaints", json={"source": "phone", "text": "x"}).status_code == 401
    assert login("contractor").post("/complaints", json={"source": "phone", "text": "x"}).status_code == 403


def test_the_bot_never_messages_anyone_about_a_staff_logged_ticket(db):
    staff = login("staff")
    ticket = staff.post("/complaints", json={"source": "walk_in", "text": "Lif Blok A rosak"}).json()["id"]
    with get_engine().begin() as conn:  # as if the AI had sorted it: a common-area lift fault
        conn.execute(text("UPDATE complaints SET status = 'open', route = 'staff', location = 'common_area', "
                          "complaint_type = 'lift', urgency = 'high' WHERE id = :c"), {"c": ticket})
    message = staff.post(f"/complaints/{ticket}/message", json={"text": "We are coming"})
    assert message.status_code == 409 and "Call the person back" in message.json()["detail"]
    assigned = staff.post(f"/complaints/{ticket}/assign", json={"company_id": db["company"]})
    assert assigned.status_code == 200 and assigned.json()["sent_to_resident"] is False
    contractor = login("contractor")
    job = next(j for j in contractor.get("/jobs").json() if j["ticket"] == assigned.json()["ticket"])
    for step, note in (("accepted", None), ("in_progress", None), ("done", "Lift motor reset")):
        result = contractor.post(f"/jobs/{job['id']}/status", json={"status": step, "note": note})
        assert result.status_code == 200 and result.json()["sent_to_resident"] is False
    closed = staff.post(f"/complaints/{ticket}/close")
    assert closed.status_code == 200 and closed.json()["sent_to_resident"] is False
    assert db["sent"] == []


def test_approval_works_without_a_chat(db):
    staff = login("staff")
    ticket = staff.post("/complaints", json={"source": "phone", "text": "Saya minta pampasan untuk kereta"}).json()["id"]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET status = 'waiting_approval', route = 'approval' WHERE id = :c"),
                     {"c": ticket})
    result = staff.post(f"/complaints/{ticket}/decision", json={"approve": False, "reply": "Not covered."})
    assert result.status_code == 200 and result.json() == {"ticket": result.json()["ticket"], "status": "rejected",
                                                           "sent_to_resident": False}


def test_no_auto_reply_for_a_staff_logged_ticket(db, monkeypatch):
    """Route A needs a chat to answer in; a phoned-in rule question becomes a staff ticket with the rule answer."""
    staff = login("staff")
    ticket = staff.post("/complaints", json={"source": "phone", "text": "Pukul berapa kolam tutup?"}).json()["id"]
    monkeypatch.setattr(workflow, "run_graph", lambda *args: {
        "ai_ok": True, "route": "auto_reply", "status": "auto_replied", "route_reasons": [],
        "urgency": "low", "complaint_type": "facilities", "rule_quoted": "Rule 4.1", "draft_reply": "Pool closes 10 pm."})
    workflow.process_complaint(ticket, "Pukul berapa kolam tutup?", True)
    page = staff.get(f"/complaints/{ticket}").json()
    assert page["route"] == "staff" and page["status"] == "open"
    assert "logged_by_staff" in page["route_reasons"]
    assert page["draft_reply"] == "Pool closes 10 pm."  # staff read the rule answer to the caller


def test_database_refuses_a_ticket_with_no_owner(db):
    with pytest.raises(IntegrityError), get_engine().begin() as conn:
        conn.execute(text("INSERT INTO complaints (text, source) VALUES ('x', 'telegram')"))
    with pytest.raises(IntegrityError), get_engine().begin() as conn:
        conn.execute(text("INSERT INTO complaints (text, source) VALUES ('x', 'phone')"))  # no logged_by
