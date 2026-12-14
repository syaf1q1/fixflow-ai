"""Day 3 step 4: the approval route pauses (LangGraph interrupt, kept in Postgres) until staff decide.

Real graph, real checkpointer, real API and login; only the AI and Telegram are fakes.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import ratelimit
from app.ai import graph
from app.ai.checkpoint import postgres_saver, thread_config
from app.ai.schemas import Classification, Draft
from app.ai.workflow import DecisionError, decide
from app.bot import handlers
from app.bot.handlers import MESSAGES
from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.security.passwords import hash_password

RESIDENT = 900000071  # fake Telegram user id
UNIT = "B-14-01"
DOMAIN = "@test-approval.fixflow.test"
PASSWORD = "Test-Password-2026"


def fake_ai(request_type, route):
    def call(step, prompt, schema, complaint_id=None):
        if step == "classify":
            return Classification(complaint_type="renovation", urgency="low", location="own_unit",
                                  request_type=request_type, suggested_route=route, reason="test")
        return Draft(reply_to_resident="The management will review your request.", job_note_for_contractor="-")
    return call


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    for complaint_id in conn.execute(text(mine), {"t": RESIDENT}).scalars():
        postgres_saver().delete_thread(thread_config(complaint_id)["configurable"]["thread_id"])
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM audit_log WHERE target IN (SELECT 'complaint:' || id FROM ({mine}) x)"),
                 {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def setup(monkeypatch):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": RESIDENT, "u": UNIT})
            staff_id = conn.execute(
                text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                     "VALUES (:e, :p, 'staff', true) RETURNING id"),
                {"e": "jmb" + DOMAIN, "p": hash_password(PASSWORD)},
            ).scalar_one()
    except OperationalError:
        pytest.skip("Database not running")
    ratelimit.reset(RESIDENT)
    sent = []

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))

    async def fake_typing(chat_id):
        pass

    for module in (handlers, complaints_router):
        monkeypatch.setattr(module, "send_message", fake_send)
    monkeypatch.setattr(handlers, "send_typing", fake_typing)
    monkeypatch.setattr(graph, "call_structured", fake_ai("request_permission", "approval"))
    monkeypatch.setattr(graph, "pick_rule", lambda text_in, complaint_id=None: None)
    yield staff_id, sent
    ratelimit.reset(RESIDENT)
    with get_engine().begin() as conn:
        clean(conn)


def new_permission_request():
    update = {"message": {"chat": {"id": RESIDENT, "type": "private"}, "from": {"id": RESIDENT},
                          "text": "Boleh saya dapat kebenaran khas untuk renovate hari Ahad?"}}
    asyncio.run(handlers.handle_update(update))
    with get_engine().connect() as conn:
        return conn.execute(text(
            "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id = :t ORDER BY c.id DESC LIMIT 1"), {"t": RESIDENT}).scalar_one()


def ticket(complaint_id):
    with get_engine().connect() as conn:
        row = conn.execute(text("SELECT * FROM complaints WHERE id = :c"), {"c": complaint_id}).mappings().one()
        events = conn.execute(text("SELECT event FROM complaint_events WHERE complaint_id = :c ORDER BY id"),
                              {"c": complaint_id}).scalars().all()
    return row, events


def staff_client():
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": "jmb" + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def test_permission_request_pauses_and_is_kept_in_postgres(setup):
    complaint_id = new_permission_request()
    row, _ = ticket(complaint_id)
    assert row["status"] == "waiting_approval"
    paused = postgres_saver().get_tuple(thread_config(complaint_id))
    assert paused is not None and paused.checkpoint is not None  # survives a restart of the app


def test_finished_workflows_leave_nothing_in_the_checkpoint_store(setup, monkeypatch):
    monkeypatch.setattr(graph, "call_structured", fake_ai("report_problem", "staff"))
    complaint_id = new_permission_request()  # same text, but the fake AI now says: a repair for staff
    assert ticket(complaint_id)[0]["status"] == "open"
    assert postgres_saver().get_tuple(thread_config(complaint_id)) is None


def test_staff_approve_with_an_edited_reply_and_the_resident_gets_it(setup):
    staff_id, sent = setup
    complaint_id = new_permission_request()
    sent.clear()
    reply = "Yes, approved this once for Sunday 9 am to 1 pm. Please show permit RN-000008 at the guardhouse."
    response = staff_client().post(f"/complaints/{complaint_id}/decision", json={"approve": True, "reply": reply})
    assert response.status_code == 200
    assert response.json() == {"ticket": handlers.ticket_no(complaint_id), "status": "approved",
                               "sent_to_resident": True}
    row, events = ticket(complaint_id)
    assert row["status"] == "approved" and row["approved_by"] == staff_id and row["draft_reply"] == reply
    assert events[-1] == "approved"
    assert sent == [(RESIDENT, MESSAGES["decision"].format(ticket=handlers.ticket_no(complaint_id), reply=reply))]
    assert postgres_saver().get_tuple(thread_config(complaint_id)) is None  # resumed and finished


def test_staff_reject_closes_the_ticket(setup):
    staff_id, _ = setup
    complaint_id = new_permission_request()
    result = decide(complaint_id, staff_id, approve=False, reply="Sorry, Rule 1.1 does not allow Sunday work.")
    assert result.status == "rejected"
    row, _ = ticket(complaint_id)
    assert row["status"] == "rejected" and row["closed_at"] is not None and row["sla_due_at"] is None


def test_a_ticket_can_only_be_decided_once(setup):
    staff_id, _ = setup
    complaint_id = new_permission_request()
    decide(complaint_id, staff_id, approve=True, reply="Approved.")
    with pytest.raises(DecisionError) as error:
        decide(complaint_id, staff_id, approve=False, reply="Rejected after all.")
    assert error.value.status_code == 409
    assert ticket(complaint_id)[0]["status"] == "approved"


def test_decision_api_checks_login_role_and_input(setup):
    complaint_id = new_permission_request()
    url = f"/complaints/{complaint_id}/decision"
    assert TestClient(app).post(url, json={"approve": True, "reply": "ok"}).status_code == 401
    client = staff_client()
    assert client.post(url, json={"approve": True, "reply": "   "}).status_code == 422
    assert client.post(url, json={"approve": True, "reply": "x" * 1001}).status_code == 422
    assert client.post("/complaints/999999999/decision", json={"approve": True, "reply": "ok"}).status_code == 404
    assert ticket(complaint_id)[0]["status"] == "waiting_approval"  # nothing changed


def test_ticket_without_a_paused_workflow_can_still_be_decided(setup):
    staff_id, _ = setup
    complaint_id = new_permission_request()
    postgres_saver().delete_thread(thread_config(complaint_id)["configurable"]["thread_id"])  # e.g. made before step 4
    assert decide(complaint_id, staff_id, approve=True, reply="Approved.").status == "approved"
