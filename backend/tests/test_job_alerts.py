"""Day 7: how a JMB contractor learns about a job, where to go and by when (FR-24).

- When staff assign a job, the company's verified contractor logins get an email (no resident details).
- Each job shows the office's due time (from the urgency) and is marked overdue while still open.
- A ticket logged by staff without a unit says "Common area", never "None (Block None)".
- A common-area job shows only the block, never the reporting resident's unit (privacy).
Uses the Docker database (skipped if it is down). Test logins, companies and tickets are removed afterwards.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.routers import jobs as jobs_router
from app.routers.jobs import where_text
from app.security.passwords import hash_password

DOMAIN = "@test-alerts.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY, OTHER = "Alerts Test Lift Sdn Bhd", "Alerts Test Other Sdn Bhd"
SECRET_WORDS = "Ahmad 012-3456789 rosak"


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN staff_users s ON s.id = c.logged_by WHERE s.email LIKE :d"
    d = {"d": "%" + DOMAIN}
    for table in ("complaint_events", "jobs", "ai_runs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), d)
    conn.execute(text("DELETE FROM audit_log WHERE actor_id IN (SELECT id FROM staff_users WHERE email LIKE :d) "
                      "AND actor_type IN ('staff', 'contractor')"), d)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), d)
    conn.execute(text("DELETE FROM contractor_companies WHERE name IN (:a, :b)"), {"a": COMPANY, "b": OTHER})


@pytest.fixture
def db(monkeypatch):
    emails = []
    monkeypatch.setattr(complaints_router, "process_complaint", lambda *args: None)  # no real AI
    monkeypatch.setattr(complaints_router, "send_new_job_email", lambda to, **job: emails.append((to, job)))
    monkeypatch.setattr("app.job_emails.can_deliver", lambda address: True)  # as with Mailpit, whatever .env says

    async def no_telegram(chat_id, message):
        return None

    monkeypatch.setattr(complaints_router, "send_message", no_telegram)
    monkeypatch.setattr(jobs_router, "send_message", no_telegram)
    try:
        with get_engine().begin() as conn:
            clean(conn)
            company, other = (conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'lift') "
                                                "RETURNING id"), {"n": name}).scalar_one() for name in (COMPANY, OTHER))
            for email, role, company_id, verified in (
                ("staff", "staff", None, True),
                ("lift1", "contractor", company, True),
                ("lift2", "contractor", company, True),
                ("lift-new", "contractor", company, False),  # has not verified the email yet: no job emails
                ("other", "contractor", other, True),
            ):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, :v, :c)"),
                             {"e": email + DOMAIN, "p": hash_password(PASSWORD), "r": role, "v": verified,
                              "c": company_id})
    except OperationalError:
        pytest.skip("Database not running")
    yield {"emails": emails, "company": company}
    with get_engine().begin() as conn:
        clean(conn)


def login(name):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": name + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def new_ticket(staff, unit=None, urgency="high", hours_ago=0):
    ticket = staff.post("/complaints", json={"source": "phone", "unit": unit, "text": SECRET_WORDS}).json()["id"]
    with get_engine().begin() as conn:  # as if the AI had sorted it
        conn.execute(text("UPDATE complaints SET status = 'open', route = 'staff', location = 'common_area', "
                          "complaint_type = 'lift', urgency = :u, job_note = 'Lift stops at level 5', "
                          "created_at = now() - make_interval(hours => :h), "
                          "sla_due_at = NULL WHERE id = :c"),  # no saved due time: it comes from the urgency
                     {"u": urgency, "h": hours_ago, "c": ticket})
    return ticket


def test_where_text():
    assert where_text("A-12-03", "A", "common_area") == "Block A – common area (see the job note)"
    assert "A-12-03" not in where_text("A-12-03", "A", "common_area")  # the reporter's home is not shown
    assert where_text("A-12-03", "A", "own_unit") == "A-12-03 (Block A)"
    assert where_text("A-12-03", "A", None) == "A-12-03 (Block A)"
    assert where_text(None, None, "common_area") == "Common area (see the job note)"
    assert where_text(None, "B", None) == "Block B – common area (see the job note)"
    assert where_text(None, None, "own_unit") == "No unit given"
    assert "None" not in where_text(None, None, None)


def test_assigning_emails_only_the_companys_verified_contractors(db):
    staff = login("staff")
    ticket = new_ticket(staff, unit="A-12-03")
    result = staff.post(f"/complaints/{ticket}/assign", json={"company_id": db["company"]})
    assert result.status_code == 200 and result.json()["contractor_emails"] == 2
    assert sorted(to for to, _ in db["emails"]) == ["lift1" + DOMAIN, "lift2" + DOMAIN]
    job = db["emails"][0][1]
    assert job["ticket"] == result.json()["ticket"] and job["urgency"] == "high" and job["job_type"] == "lift"
    assert job["where"] == "Block A – common area (see the job note)" and "A-12-03" not in str(job)
    assert "(Malaysia time)" in job["due"]
    everything = str(job)
    assert "Ahmad" not in everything and "012" not in everything  # no resident words in an email
    assert "Lift stops" not in everything  # the job note stays behind the login


def test_a_mail_error_never_undoes_the_assignment(db, monkeypatch):
    def broken(to, **job):
        raise OSError("SMTP down")

    monkeypatch.setattr(complaints_router, "send_new_job_email", broken)
    staff = login("staff")
    ticket = new_ticket(staff)
    assert staff.post(f"/complaints/{ticket}/assign", json={"company_id": db["company"]}).status_code == 200
    assert any(j["ticket"] == f"FF-{ticket:06d}" for j in login("lift1").get("/jobs").json())


def test_job_shows_where_and_due_time_and_overdue(db):
    staff = login("staff")
    late = new_ticket(staff, urgency="high", hours_ago=30)  # high = 24 hours: overdue
    on_time = new_ticket(staff, unit="B-03-02", urgency="normal")
    for ticket in (late, on_time):
        staff.post(f"/complaints/{ticket}/assign", json={"company_id": db["company"]})
    contractor = login("lift1")
    jobs = {j["ticket"]: j for j in contractor.get("/jobs").json()}
    late_job, on_time_job = jobs[f"FF-{late:06d}"], jobs[f"FF-{on_time:06d}"]
    assert late_job["overdue"] is True and late_job["where"].startswith("Common area")
    assert on_time_job["overdue"] is False and on_time_job["where"] == "Block B – common area (see the job note)"
    assert on_time_job["due_at"] > on_time_job["reported_at"]
    for step, note in (("accepted", None), ("in_progress", None), ("done", "Reset the lift")):
        contractor.post(f"/jobs/{late_job['id']}/status", json={"status": step, "note": note})
    done = next(j for j in contractor.get("/jobs").json() if j["id"] == late_job["id"])
    assert done["overdue"] is False  # the contractor finished: waiting for the office, not late any more


def test_real_mail_server_skips_reserved_test_addresses(monkeypatch):
    from types import SimpleNamespace

    from app import mailer

    monkeypatch.setattr(mailer, "load_settings", lambda: SimpleNamespace(smtp_user=""))
    assert mailer.can_deliver("lift@contractors.fixflow.test")  # Mailpit catches everything
    monkeypatch.setattr(mailer, "load_settings", lambda: SimpleNamespace(smtp_user="office@example.com"))
    for address in ("lift@contractors.fixflow.test", "a@b.example", "a@b.invalid", "A@B.LOCALHOST"):
        assert not mailer.can_deliver(address)  # would only bounce back to the office mailbox
    assert mailer.can_deliver("lift@contohlif.com.my")
