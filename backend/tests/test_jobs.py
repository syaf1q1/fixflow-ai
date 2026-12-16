"""Day 4 step 3: JMB panel contractors (docs/WORKFLOWS.md 4.1).

Staff assign a panel company; the contractor sees only their own company's jobs and moves them
accepted -> in_progress -> done; the bot tells the resident. Real API, login and database; Telegram is a fake.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import photos
from app.bot.handlers import MESSAGES, ticket_no
from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.routers import jobs as jobs_router
from app.security.passwords import hash_password

RESIDENT = 900000092
UNIT = "B-12-02"
DOMAIN = "@test-jobs.fixflow.test"
PASSWORD = "Test-Password-2026"
MINE, OTHER, OLD = "Test Electric (job tests)", "Test Plumbing (job tests)", "Test Retired (job tests)"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100
SECRET_WORDS = "Ahmad 012-3456789 corridor light"


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM jobs WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM audit_log WHERE actor_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name IN (:a, :b, :c)"), {"a": MINE, "b": OTHER, "c": OLD})


def login(email):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client


@pytest.fixture
def env(monkeypatch, tmp_path):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            resident = conn.execute(text(
                "INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                "SELECT id, :t, :t FROM units WHERE unit_no = :u RETURNING id"), {"t": RESIDENT, "u": UNIT}).scalar_one()
            ids = {}
            for name, trade, active in ((MINE, "electrical", True), (OTHER, "plumbing", True), (OLD, "electrical", False)):
                ids[name] = conn.execute(text(
                    "INSERT INTO contractor_companies (name, trade, active) VALUES (:n, :t, :a) RETURNING id"),
                    {"n": name, "t": trade, "a": active}).scalar_one()
            for email, role, company in (("staff", "staff", None), ("electric", "contractor", ids[MINE]),
                                         ("plumber", "contractor", ids[OTHER])):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, company_id, email_verified) "
                                  "VALUES (:e, :p, :r, :c, true)"),
                             {"e": email + DOMAIN, "p": hash_password(PASSWORD), "r": role, "c": company})
    except OperationalError:
        pytest.skip("Database not running")
    sent = []

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))

    for module in (complaints_router, jobs_router):
        monkeypatch.setattr(module, "send_message", fake_send)
    monkeypatch.setattr(photos, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(complaints_router, "UPLOAD_DIR", tmp_path)

    def add(location="common_area", status="open", complaint_type="electrical"):
        with get_engine().begin() as conn:
            return conn.execute(text(
                "INSERT INTO complaints (resident_id, text, urgency, status, route, complaint_type, location, job_note) "
                "VALUES (:r, :t, 'normal', :s, 'staff', :ty, :l, 'Corridor light level 3 broken.') RETURNING id"),
                {"r": resident, "t": SECRET_WORDS, "s": status, "ty": complaint_type, "l": location}).scalar_one()

    yield {"staff": login("staff" + DOMAIN), "electric": login("electric" + DOMAIN),
           "plumber": login("plumber" + DOMAIN), "add": add, "sent": sent, "ids": ids, "photos": tmp_path}
    with get_engine().begin() as conn:
        clean(conn)


def status_of(complaint_id):
    with get_engine().begin() as conn:
        return conn.execute(text("SELECT status FROM complaints WHERE id = :c"), {"c": complaint_id}).scalar_one()


def assign(env, complaint_id, company=MINE, **extra):
    return env["staff"].post(f"/complaints/{complaint_id}/assign", json={"company_id": env["ids"][company], **extra})


def my_job(client, complaint_id):
    return next(j for j in client.get("/jobs").json() if j["ticket"] == ticket_no(complaint_id))


def test_panel_lists_active_companies_with_the_right_trade_first(env):
    complaint_id = env["add"]()
    companies = env["staff"].get(f"/complaints/{complaint_id}/companies").json()
    names = [c["name"] for c in companies]
    assert OLD not in names  # inactive companies cannot be picked
    assert companies[0]["trade"] == "electrical" and companies[0]["suggested"]
    assert names.index(MINE) < names.index(OTHER)


def test_assign_tells_the_resident_and_sets_the_ticket(env):
    complaint_id = env["add"]()
    response = assign(env, complaint_id, note="Bring a ladder.")
    assert response.status_code == 200 and response.json()["sent_to_resident"]
    assert status_of(complaint_id) == "assigned"
    assert env["sent"][-1] == (RESIDENT, MESSAGES["assigned"].format(ticket=ticket_no(complaint_id), company=MINE))
    page = env["staff"].get(f"/complaints/{complaint_id}").json()
    assert page["jobs"][0]["company"] == MINE and page["job_note"] == "Bring a ladder."
    assert page["timeline"][-1]["event"] == "assigned"


@pytest.mark.parametrize("location, status", [("own_unit", "open"), ("common_area", "waiting_approval"),
                                              ("common_area", "closed"), ("common_area", "auto_replied")])
def test_cannot_assign_own_unit_or_finished_tickets(env, location, status):
    complaint_id = env["add"](location=location, status=status)
    assert assign(env, complaint_id).status_code == 409
    assert not env["sent"]


def test_cannot_assign_twice_or_an_inactive_company(env):
    complaint_id = env["add"]()
    assert assign(env, complaint_id, company=OLD).status_code == 422
    assert assign(env, complaint_id).status_code == 200
    assert assign(env, complaint_id, company=OTHER).status_code == 409  # one contractor at a time


def test_roles_are_checked_on_the_server(env):
    complaint_id = env["add"]()
    assert env["electric"].post(f"/complaints/{complaint_id}/assign", json={"company_id": 1}).status_code == 403
    assert env["electric"].get(f"/complaints/{complaint_id}").status_code == 403
    assert env["staff"].get("/jobs").status_code == 403
    assert TestClient(app).get("/jobs").status_code == 401


def test_contractor_sees_only_own_jobs_and_no_resident_details(env):
    mine, theirs = env["add"](), env["add"](complaint_type="plumbing")
    assign(env, mine)
    assign(env, theirs, company=OTHER)
    jobs = env["electric"].get("/jobs").json()
    tickets = [j["ticket"] for j in jobs]
    assert ticket_no(mine) in tickets and ticket_no(theirs) not in tickets
    job = my_job(env["electric"], mine)
    assert job["job_note"] == "Corridor light level 3 broken."
    assert job["where"] == "Block B – common area (see the job note)"  # the block only, never the resident's unit
    assert SECRET_WORDS not in str(jobs) and str(RESIDENT) not in str(jobs)
    # Another company's job looks like it does not exist.
    other_job = my_job(env["plumber"], theirs)["id"]
    assert env["electric"].post(f"/jobs/{other_job}/status", json={"status": "accepted"}).status_code == 404


def test_job_steps_in_order_and_resident_updates(env):
    complaint_id = env["add"]()
    assign(env, complaint_id)
    client = env["electric"]
    job = my_job(client, complaint_id)["id"]
    ticket = ticket_no(complaint_id)
    assert client.post(f"/jobs/{job}/status", json={"status": "done", "note": "x"}).status_code == 409  # skip
    assert client.post(f"/jobs/{job}/status", json={"status": "accepted"}).status_code == 200
    assert status_of(complaint_id) == "assigned"
    assert client.post(f"/jobs/{job}/status", json={"status": "accepted"}).status_code == 409  # twice
    response = client.post(f"/jobs/{job}/status", json={"status": "in_progress"})
    assert response.json()["sent_to_resident"] and status_of(complaint_id) == "in_progress"
    assert env["sent"][-1][1] == MESSAGES["job_in_progress"].format(ticket=ticket, company=MINE)
    assert client.post(f"/jobs/{job}/status", json={"status": "done"}).status_code == 422  # note needed
    assert client.post(f"/jobs/{job}/status", json={"status": "done", "note": "Changed the LED tube."}).status_code == 200
    assert status_of(complaint_id) == "done"
    assert env["sent"][-1][1] == MESSAGES["job_done"].format(ticket=ticket, company=MINE)
    assert client.post(f"/jobs/{job}/status", json={"status": "verified"}).status_code == 422  # staff only
    # Staff see the contractor's steps in the timeline, by company name.
    timeline = env["staff"].get(f"/complaints/{complaint_id}").json()["timeline"]
    assert [e["event"] for e in timeline][-3:] == ["job_accepted", "job_in_progress", "job_done"]
    assert timeline[-1]["by"] == MINE and timeline[-1]["detail"] == "Changed the LED tube."
    # Closing the ticket marks the job verified; the contractor can no longer change it.
    assert env["staff"].post(f"/complaints/{complaint_id}/close").status_code == 200
    assert my_job(client, complaint_id)["status"] == "verified"
    assert client.post(f"/jobs/{job}/status", json={"status": "done", "note": "again"}).status_code == 409


def test_work_photo_checks(env):
    complaint_id = env["add"]()
    assign(env, complaint_id)
    client = env["electric"]
    job = my_job(client, complaint_id)["id"]
    jpeg = {"Content-Type": "image/jpeg"}
    assert client.post(f"/jobs/{job}/photo", content=JPEG, headers=jpeg).status_code == 409  # not started
    client.post(f"/jobs/{job}/status", json={"status": "accepted"})
    client.post(f"/jobs/{job}/status", json={"status": "in_progress"})
    assert client.post(f"/jobs/{job}/photo", content=b"<script>", headers=jpeg).status_code == 415
    too_big = JPEG + b"0" * (5 * 1024 * 1024)
    assert client.post(f"/jobs/{job}/photo", content=too_big, headers=jpeg).status_code == 413
    assert client.post(f"/jobs/{job}/photo", content=JPEG, headers=jpeg).status_code == 204
    assert client.post(f"/jobs/{job}/photo", content=JPEG + b"1", headers=jpeg).status_code == 204  # replace
    assert len(list(env["photos"].iterdir())) == 1  # the old photo was removed
    assert env["plumber"].post(f"/jobs/{job}/photo", content=JPEG, headers=jpeg).status_code == 404
    assert my_job(client, complaint_id)["has_photo"]
    photo = env["staff"].get(f"/complaints/{complaint_id}/jobs/{job}/photo")
    assert photo.status_code == 200 and photo.content == JPEG + b"1"
    assert env["electric"].get(f"/complaints/{complaint_id}/jobs/{job}/photo").status_code == 403
