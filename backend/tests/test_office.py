"""Improvement guide items 4 and 11: the responsible staff member and escalation (FR-37), and unit history (FR-38).

Guide test (item 4): a demo ticket left unassigned past its deadline is escalated ONCE to the manager, who can then
make a staff member responsible. Guide test (item 11): a unit's history shows its tickets, a shared lift report links
to the main building ticket, and "paip pecah" from inside a unit still triggers the emergency rules.
Uses the Docker database (skipped if down). Emails are captured, never sent. Test data is removed afterwards.
"""


import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import escalation, job_emails
from app.ai.rules import find_emergencies
from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

RESIDENT = 900000141  # fake Telegram user id
UNIT = "A-01-03"
DOMAIN = "@test-office.fixflow.test"
PASSWORD = "Test-Password-2026"


def clean(conn):
    mine = ("SELECT c.id FROM complaints c LEFT JOIN residents r ON r.id = c.resident_id "
            "WHERE r.telegram_user_id = :t OR c.text LIKE 'Office test%'")
    for table in ("complaint_events", "jobs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"UPDATE complaints SET same_as = NULL WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def office(monkeypatch):
    sent = []
    monkeypatch.setattr(escalation, "send_email", lambda to, subject, body, html=None: sent.append((to, subject)))
    monkeypatch.setattr(escalation, "can_deliver", lambda address: address.endswith(DOMAIN))
    # The "you are responsible" email looks up the address through app.job_emails (staff_address). With real Gmail
    # in .env, can_deliver refuses made-up .test addresses, so allow only this test's addresses here too.
    monkeypatch.setattr(job_emails, "can_deliver", lambda address: address.endswith(DOMAIN))
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = :u AND property_id = 1"), {"t": RESIDENT, "u": UNIT})
            ids = {}
            company = conn.execute(text("SELECT min(id) FROM contractor_companies")).scalar_one()
            for role in ("staff", "admin", "contractor"):
                ids[role] = conn.execute(text(
                    "INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                    "VALUES (:e, :p, :r, true, :c) RETURNING id"),
                    {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role,
                     "c": company if role == "contractor" else None}).scalar_one()
            # FR-44: staff may only be made responsible in properties they may open
            # FR-45: JMB admins are per property too; the escalation goes to this property's JMB admins
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:s, 1), (:a, 1)"),
                         {"s": ids["staff"], "a": ids["admin"]})
    except OperationalError:
        pytest.skip("Database not running")
    clients = {}
    for role in ("staff", "admin", "contractor"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        clients[role] = client
    yield {**clients, "ids": ids, "sent": sent}
    with get_engine().begin() as conn:
        clean(conn)


def ticket(words="Office test lampu koridor rosak", urgency="normal", location="common_area", kind="electrical",
           hours_ago=1.0, status="open", same_as=None):
    with get_engine().begin() as conn:
        return conn.execute(text(
            "INSERT INTO complaints (resident_id, text, status, urgency, complaint_type, route, location, created_at, "
            "same_as) SELECT id, :w, :s, :u, :k, 'staff', :l, now() - make_interval(secs => :h * 3600), :m "
            "FROM residents WHERE telegram_user_id = :t RETURNING id"),
            {"w": words, "s": status, "u": urgency, "k": kind, "l": location, "h": hours_ago, "m": same_as,
             "t": RESIDENT}).scalar_one()


def events(complaint_id):
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT event, actor_type, detail FROM complaint_events WHERE complaint_id = :c "
                                 "ORDER BY id"), {"c": complaint_id}).all()


# ---------- FR-37: responsible staff and escalation ----------

def test_unassigned_overdue_ticket_is_escalated_once_then_assigned(office):
    late = ticket(urgency="high", hours_ago=30)  # target 24 h: overdue, nobody responsible
    on_time = ticket(urgency="high", hours_ago=2)
    assert escalation.escalate_overdue(only=[late, on_time]) == 1
    assert escalation.escalate_overdue(only=[late, on_time]) == 0  # never twice
    assert office["sent"] == [("admin" + DOMAIN, f"HuniOne: FF-{late:06d} escalated")]
    (event,) = [e for e in events(late) if e.event == "escalated"]
    assert event.actor_type == "system" and "nobody is responsible" in event.detail and "admin" + DOMAIN in event.detail
    board = office["staff"].get("/complaints", params={"q": f"FF-{late:06d}"}).json()
    assert board[0]["escalated"] is True and board[0]["owner"] is None
    # The manager makes a staff member responsible; that person is emailed and sees it under "Only my tickets".
    answer = office["admin"].post(f"/complaints/{late}/owner", json={"staff_id": office["ids"]["staff"]})
    assert answer.status_code == 200 and answer.json()["owner"] == "staff" + DOMAIN
    assert ("staff" + DOMAIN, f"HuniOne: you are responsible for FF-{late:06d}") in office["sent"]
    assert ("responsible", "staff", "staff" + DOMAIN) in [tuple(e) for e in events(late)]
    mine = office["staff"].get("/complaints", params={"mine": True, "page": 1}).json()
    assert [r["id"] for r in mine["items"]] == [late]
    assert office["staff"].get(f"/complaints/{late}").json()["owner_id"] == office["ids"]["staff"]


def test_staff_escalate_by_hand_with_a_reason(office):
    case = ticket()
    answer = office["staff"].post(f"/complaints/{case}/escalate", json={"reason": "Resident called three times"})
    assert answer.status_code == 200 and answer.json()["managers_told"] == 1
    (event,) = [e for e in events(case) if e.event == "escalated"]
    assert event.detail.startswith("Resident called three times") and event.actor_type == "staff"
    assert office["staff"].post(f"/complaints/{case}/escalate", json={"reason": "x"}).status_code == 422


def test_owner_rules(office):
    case = ticket()
    staff = office["staff"]
    assert staff.post(f"/complaints/{case}/owner", json={"staff_id": office["ids"]["contractor"]}).status_code == 422
    assert staff.post(f"/complaints/{case}/owner", json={"staff_id": None}).json()["owner"] is None
    assert office["contractor"].post(f"/complaints/{case}/owner", json={"staff_id": None}).status_code == 403
    assert office["contractor"].get("/office/staff").status_code == 403
    emails = [s["email"] for s in staff.get("/office/staff").json()]
    assert "staff" + DOMAIN in emails and "contractor" + DOMAIN not in emails
    closed = ticket(status="closed")
    assert staff.post(f"/complaints/{closed}/escalate", json={"reason": "Too late"}).status_code == 409
    assert staff.post("/complaints/999999999/owner", json={"staff_id": None}).status_code == 404


# ---------- FR-38: unit history ----------

def test_unit_history_shows_places_responsibility_and_the_main_ticket(office):
    main = ticket("Office test lif Blok A rosak", kind="lift", urgency="high")  # the building ticket
    tap = ticket("Office test paip dalam bilik air bocor", kind="plumbing", location="own_unit", hours_ago=48)
    light = ticket("Office test lampu koridor", hours_ago=24)
    lift = ticket("Office test lif rosak lagi", kind="lift", status="linked", same_as=main, hours_ago=0.5)
    with get_engine().begin() as conn:  # the joined report's main ticket belongs to the same unit here, so move it
        conn.execute(text("UPDATE complaints SET resident_id = NULL, source = 'phone', logged_by = :s, unit_id = NULL "
                          "WHERE id = :m"), {"s": office["ids"]["staff"], "m": main})
    history = office["staff"].get("/units/a-01-03/history").json()
    rows = {r["id"]: r for r in history["tickets"]}
    assert history["unit"] == "A-01-03" and set(rows) == {tap, light, lift}
    assert [r["id"] for r in history["tickets"]] == [lift, light, tap]  # newest first
    assert rows[tap]["where"] == "Inside the unit" and rows[tap]["responsibility"].startswith("Owner")
    assert rows[light]["where"].startswith("Common area") and rows[light]["responsibility"] == "JMB office"
    assert rows[lift]["main_ticket"] == {"id": main, "ticket": f"FF-{main:06d}"} and rows[lift]["status"] == "open"
    assert "Office test" not in str(history) and str(RESIDENT) not in str(history)  # no messages, no Telegram ids


def test_repeated_problems_are_flagged_and_bad_units_refused(office):
    first = ticket("Office test paip bocor", kind="plumbing", location="own_unit", hours_ago=24 * 30)
    second = ticket("Office test paip bocor lagi", kind="plumbing", location="own_unit", hours_ago=2)
    other = ticket("Office test bising", kind="noise", hours_ago=5)
    ticket("Office test lampu koridor tingkat 1", hours_ago=3)  # two common-area lights: different places,
    corridor = ticket("Office test lampu koridor tingkat 2", hours_ago=4)  # not a repeated fault
    rows = {r["id"]: r for r in office["staff"].get(f"/units/{UNIT}/history").json()["tickets"]}
    assert rows[first]["repeated"] and rows[second]["repeated"] and not rows[other]["repeated"]
    assert not rows[corridor]["repeated"]
    assert office["staff"].get("/units/1-99-99/history").status_code == 422  # letter-floor-unit (any letter)
    assert office["staff"].get("/units/B-99-99/history").status_code == 404
    assert office["contractor"].get(f"/units/{UNIT}/history").status_code == 403


def test_a_burst_pipe_inside_a_unit_is_still_an_emergency():
    assert find_emergencies("Paip pecah dalam bilik air unit saya, air banyak keluar")
