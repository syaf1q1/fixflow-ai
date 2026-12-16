"""Day 4 step 5: end-to-end stories, from a Telegram message to the staff and contractor website and back.

Each test is one full story through the REAL bot code, LangGraph workflow, routing rules, database, login and API.
Only the AI answers and Telegram itself are fakes, so the stories are repeatable and free. At the end of each story
the audit log must show who did what (FR-25). The same stories are run by hand with the real AI in docs/TESTING.md 4.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import ratelimit
from app.ai import graph, house_rules, renovation_summary
from app.ai.checkpoint import postgres_saver, thread_config
from app.ai.schemas import Classification, Draft, RenovationSummary
from app.bot import handlers
from app.bot.handlers import GUARDHOUSE_PHONE, MESSAGES, renovation_no, ticket_no
from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.routers import jobs as jobs_router
from app.routers import renovations as renovations_router
from app.security.passwords import hash_password

RESIDENT = 900000094  # fake Telegram user id
UNIT = "B-12-04"
DOMAIN = "@test-e2e.fixflow.test"
COMPANY = "Test Elektrik (e2e)"
PASSWORD = "Test-Password-2026"
MALAYSIA_TIME = timezone(timedelta(hours=8))
POOL_RULE = house_rules.RuleMatch("Rule 4.1", "The swimming pool is open from 7:00 am to 10:00 pm.", 0.3)


class FakeAI:
    """One scripted answer per AI step: the classification, the house rule and the draft."""

    def __init__(self, complaint_type, urgency, location, request_type, route, rule=None, reply="Noted."):
        self.answer = Classification(complaint_type=complaint_type, urgency=urgency, location=location,
                                     request_type=request_type, suggested_route=route, reason="e2e test")
        self.rule, self.reply = rule, reply

    def call(self, step, prompt, schema, complaint_id=None):
        if step == "classify":
            return self.answer
        if step == "draft":
            return Draft(reply_to_resident=self.reply, job_note_for_contractor="Corridor light level 3 broken.")
        return None

    def pick(self, masked_text, complaint_id=None):
        return self.rule


def my_complaints(conn):
    return conn.execute(text("SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id "
                             "WHERE r.telegram_user_id = :t"), {"t": RESIDENT}).scalars().all()


def clean(conn):
    ids = my_complaints(conn)
    for complaint_id in ids:  # paused approvals
        postgres_saver().delete_thread(thread_config(complaint_id)["configurable"]["thread_id"])
    accounts = "SELECT id FROM staff_users WHERE email LIKE :d"
    conn.execute(text("DELETE FROM complaint_events WHERE complaint_id = ANY(:i)"), {"i": ids})
    conn.execute(text("DELETE FROM jobs WHERE complaint_id = ANY(:i)"), {"i": ids})
    conn.execute(text("DELETE FROM ai_runs WHERE complaint_id = ANY(:i)"), {"i": ids})
    conn.execute(text(f"DELETE FROM audit_log WHERE (actor_type <> 'resident' AND actor_id IN ({accounts})) "
                      "OR (actor_type = 'resident' AND actor_id IN "
                      "(SELECT id FROM residents WHERE telegram_user_id = :t))"), {"d": "%" + DOMAIN, "t": RESIDENT})
    conn.execute(text("DELETE FROM complaints WHERE id = ANY(:i)"), {"i": ids})
    conn.execute(text("DELETE FROM renovation_applications WHERE resident_id IN "
                      "(SELECT id FROM residents WHERE telegram_user_id = :t)"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


def login(email):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client


@pytest.fixture
def world(monkeypatch, tmp_path):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": RESIDENT, "u": UNIT})
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'electrical') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for name, role, company_id in (("staff", "staff", None), ("admin", "admin", None),
                                           ("electric", "contractor", company)):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, company_id, email_verified) "
                                  "VALUES (:e, :p, :r, :c, true)"),
                             {"e": name + DOMAIN, "p": hash_password(PASSWORD), "r": role, "c": company_id})
    except OperationalError:
        pytest.skip("Database not running")
    phone = []  # every Telegram message the resident receives, from the bot and from the website

    async def fake_send(chat_id, message):
        assert chat_id == RESIDENT
        phone.append(message)

    async def fake_typing(chat_id):
        pass

    for module in (handlers, complaints_router, jobs_router, renovations_router):
        monkeypatch.setattr(module, "send_message", fake_send)
    monkeypatch.setattr(handlers, "send_typing", fake_typing)
    monkeypatch.setattr(renovation_summary, "call_structured", lambda *a, **k: RenovationSummary(
        summary="Kitchen retiling.", rules_that_apply=["Rule 1.1"], concerns=[]))

    def send(message_text, ai=None):
        if ai:
            monkeypatch.setattr(graph, "call_structured", ai.call)
            monkeypatch.setattr(graph, "pick_rule", ai.pick)
        ratelimit.reset(RESIDENT)  # the stories send more than 5 messages a minute
        update = {"message": {"chat": {"id": RESIDENT, "type": "private"}, "from": {"id": RESIDENT},
                              "text": message_text}}
        asyncio.run(handlers.handle_update(update))
        with get_engine().begin() as conn:
            return max(my_complaints(conn), default=None)

    yield {"send": send, "phone": phone, "company": company, "staff": login("staff" + DOMAIN),
           "admin": login("admin" + DOMAIN), "electric": login("electric" + DOMAIN)}
    ratelimit.reset(RESIDENT)
    with get_engine().begin() as conn:
        clean(conn)


def audit_actions(target):
    with get_engine().begin() as conn:
        return conn.execute(text("SELECT actor_type, action FROM audit_log WHERE target = :t ORDER BY id"),
                            {"t": target}).all()


def timeline(client, complaint_id):
    return [(e["event"], e["by"]) for e in client.get(f"/complaints/{complaint_id}").json()["timeline"]]


def test_route_a_rule_question_auto_reply_then_resident_asks_for_staff(world):
    send, phone, staff = world["send"], world["phone"], world["staff"]
    complaint_id = send("Pukul berapa kolam renang tutup?",
                        FakeAI("facilities", "low", "common_area", "ask_rule", "auto_reply", rule=POOL_RULE,
                               reply="The swimming pool closes at 10 pm."))
    ticket = ticket_no(complaint_id)
    assert phone[-1].startswith("The swimming pool closes at 10 pm.\n\n📘 Rule 4.1")
    assert f"/staff {ticket}" in phone[-1]  # the way to a person
    # The website shows it as auto-replied, with the rule and the reason.
    row = next(r for r in staff.get("/complaints", params={"tab": "auto_replied", "q": ticket}).json())
    assert row["status"] == "auto_replied" and row["route"] == "auto_reply"
    # "This did not help": /staff moves it to the staff queue; staff answer and close.
    send(f"/staff {ticket}")
    assert staff.get(f"/complaints/{complaint_id}").json()["status"] == "open"
    staff.post(f"/complaints/{complaint_id}/message", json={"text": "The kids' pool closes at 8 pm."})
    assert phone[-1].endswith("The kids' pool closes at 8 pm.")
    assert staff.post(f"/complaints/{complaint_id}/close").status_code == 200
    assert phone[-1] == MESSAGES["closed"].format(ticket=ticket) + "\n\n" + MESSAGES["ask_feedback"]
    assert [e for e, _ in timeline(staff, complaint_id)] == [
        "created", "sorted", "routed", "auto_replied", "sent_to_staff", "staff_reply", "closed"]
    actions = audit_actions(f"complaint:{complaint_id}")
    assert ("resident", "create_complaint") in actions and ("resident", "send_to_staff") in actions
    assert ("staff", "staff_reply") in actions and ("staff", "closed") in actions


def test_route_b_common_area_repair_with_a_panel_contractor(world):
    send, phone, staff, contractor = world["send"], world["phone"], world["staff"], world["electric"]
    complaint_id = send("Lampu koridor level 12 Blok B rosak, gelap waktu malam",
                        FakeAI("electrical", "normal", "common_area", "report_problem", "staff"))
    ticket = ticket_no(complaint_id)
    assert phone == [MESSAGES["received"].format(ticket=ticket)]
    # Staff: the ticket is in the staff tab with a due time; they send a panel electrician.
    row = next(r for r in staff.get("/complaints", params={"tab": "staff", "q": ticket}).json())
    assert row["due_at"] and not row["overdue"]
    companies = staff.get(f"/complaints/{complaint_id}/companies").json()
    assert companies[0]["suggested"] and companies[0]["trade"] == "electrical"
    assert staff.post(f"/complaints/{complaint_id}/assign", json={"company_id": world["company"]}).status_code == 200
    # Contractor: sees the job without the resident's words; accepts, starts, finishes with a note.
    job = next(j for j in contractor.get("/jobs").json() if j["ticket"] == ticket)
    assert "gelap" not in str(job) and job["job_note"] == "Corridor light level 3 broken."
    for step in ("accepted", "in_progress"):
        assert contractor.post(f"/jobs/{job['id']}/status", json={"status": step}).status_code == 200
    contractor.post(f"/jobs/{job['id']}/status", json={"status": "done", "note": "Replaced 2 LED tubes."})
    # Staff check and close. The resident heard about every step.
    assert staff.post(f"/complaints/{complaint_id}/close", json={"note": "Thank you for reporting."}).status_code == 200
    assert phone == [
        MESSAGES["received"].format(ticket=ticket),
        MESSAGES["assigned"].format(ticket=ticket, company=COMPANY),
        MESSAGES["job_in_progress"].format(ticket=ticket, company=COMPANY),
        MESSAGES["job_done"].format(ticket=ticket, company=COMPANY),
        MESSAGES["closed"].format(ticket=ticket) + "\n\nThank you for reporting." + "\n\n" + MESSAGES["ask_feedback"],
    ]
    assert timeline(staff, complaint_id) == [
        ("created", "Resident"), ("sorted", "AI"), ("routed", "System"),  # code decides the route, not the AI
        ("assigned", "staff" + DOMAIN), ("job_accepted", COMPANY), ("job_in_progress", COMPANY),
        ("job_done", COMPANY), ("closed", "staff" + DOMAIN)]
    assert [a for _, a in audit_actions(f"job:{job['id']}")] == ["job_accepted", "job_in_progress", "job_done"]
    assert staff.get(f"/complaints/{complaint_id}").json()["jobs"][0]["status"] == "verified"


def test_route_c_money_request_waits_for_a_person(world):
    send, phone, staff = world["send"], world["phone"], world["staff"]
    complaint_id = send("Kereta saya calar kena palang parkir. Saya minta pampasan.",
                        FakeAI("facilities", "normal", "common_area", "request_permission", "approval",
                               reply="We are sorry. The JMB will review your request."))
    ticket = ticket_no(complaint_id)
    assert phone == [MESSAGES["received"].format(ticket=ticket)]  # the AI draft is NOT sent by itself
    page = staff.get(f"/complaints/{complaint_id}").json()
    assert page["status"] == "waiting_approval" and "needs_decision:money" in page["route_reasons"]
    assert staff.get("/complaints/summary").json()["waiting_approval"] >= 1
    assert staff.post(f"/complaints/{complaint_id}/close").status_code == 409  # decide first
    edited = "We checked the CCTV. The JMB will pay for the repair; the office will call you."
    response = staff.post(f"/complaints/{complaint_id}/decision", json={"approve": True, "reply": edited})
    assert response.status_code == 200 and phone[-1].endswith(edited)
    assert ("staff", "approve_complaint") in audit_actions(f"complaint:{complaint_id}")


def test_emergency_is_told_first_and_tops_the_queue(world):
    send, phone, staff = world["send"], world["phone"], world["staff"]
    older = send("Lampu tangga rosak", FakeAI("electrical", "normal", "common_area", "report_problem", "staff"))
    complaint_id = send("Tolong! Ada orang terperangkap dalam lift Blok B",
                        FakeAI("lift", "emergency", "common_area", "report_problem", "staff"))
    assert phone[-1] == MESSAGES["emergency"].format(ticket=ticket_no(complaint_id), phone=GUARDHOUSE_PHONE)
    queue = [r["id"] for r in staff.get("/complaints").json() if r["id"] in (older, complaint_id)]
    assert queue == [complaint_id, older]


def test_renovation_permit_from_telegram_to_the_guardhouse(world, monkeypatch):
    send, phone, staff = world["send"], world["phone"], world["staff"]
    start = datetime.now(MALAYSIA_TIME).date() + timedelta(days=10)
    end = start + timedelta(days=20)
    send(f"/renovate\nKerja / Work: Retile kitchen floor\nKontraktor / Contractor: Syarikat Jubin Contoh\n"
         f"Mula / Start: {start:%d/%m/%Y}\nTamat / End: {end:%d/%m/%Y}\nPekerja / Workers: 3")
    application = next(a for a in staff.get("/renovations", params={"q": UNIT}).json())
    number = renovation_no(application["id"])
    assert phone[-1].startswith(MESSAGES["renovate_received"].split("{")[0]) and number in phone[-1]
    assert staff.post(f"/renovations/{application['id']}/summary").json()["ai_summary"].startswith("Kitchen")
    result = staff.post(f"/renovations/{application['id']}/decision", json={"approve": True}).json()
    assert result["permit_no"] in phone[-1] and "Rule 1.1" in phone[-1]
    # The guard checks the permit on a working day inside the dates.
    monkeypatch.setattr(renovations_router, "today", lambda: start if start.weekday() != 6 else start + timedelta(1))
    check = staff.get(f"/renovations/permit/{result['permit_no']}").json()
    assert check["valid_today"] and check["unit"] == UNIT
    target = f"renovation:{application['id']}"
    assert [a for _, a in audit_actions(target)] == ["apply_renovation", "renovation_approved"]


def test_admin_reads_the_audit_log_and_others_cannot(world):
    send, staff, admin = world["send"], world["staff"], world["admin"]
    complaint_id = send("Lampu koridor rosak", FakeAI("electrical", "normal", "common_area", "report_problem", "staff"))
    staff.get(f"/complaints/{complaint_id}")
    rows = admin.get("/audit", params={"target": f"complaint:{complaint_id}"}).json()
    assert [(r["actor"], r["action"]) for r in rows] == [("staff" + DOMAIN, "view_complaint"),
                                                         (f"Resident {UNIT}", "create_complaint")]
    assert str(RESIDENT) not in str(rows)  # residents are shown by unit, never by Telegram id
    assert admin.get("/audit", params={"action": "view_audit_log"}).json()[0]["actor"] == "admin" + DOMAIN
    assert admin.get("/audit", params={"action": "x'; DROP TABLE audit_log;--"}).status_code == 422
    assert staff.get("/audit").status_code == 403
    assert world["electric"].get("/audit").status_code == 403
