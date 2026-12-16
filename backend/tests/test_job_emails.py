"""FR-32: contractor and office emails about jobs, the overdue reminder and the email design.

Uses the Docker database (skipped if it is down). Test logins, companies and tickets use @test-jobmail.fixflow.test
and are removed afterwards. No email is sent: the senders are replaced by fakes that collect them.
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import job_emails, job_reminders, mailer
from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.routers import jobs as jobs_router
from app.security.passwords import hash_password

DOMAIN = "@test-jobmail.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Jobmail Test Lift Sdn Bhd"
SECRET_WORDS = "Ahmad 012-3456789 lif rosak"


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN staff_users s ON s.id = c.logged_by WHERE s.email LIKE :d"
    d = {"d": "%" + DOMAIN}
    for table in ("complaint_events", "jobs", "ai_runs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), d)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), d)
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def db(monkeypatch):
    sent: list[tuple[str, str, dict]] = []  # (kind, to, details)

    def collect(kind):
        return lambda to, **details: sent.append((kind, to, details))

    monkeypatch.setattr(complaints_router, "process_complaint", lambda *args: None)  # no real AI
    monkeypatch.setattr(complaints_router, "send_new_job_email", collect("new"))
    monkeypatch.setattr(complaints_router, "send_job_closed_email", collect("closed"))
    monkeypatch.setattr(jobs_router, "send_job_step_email", collect("step"))
    monkeypatch.setattr(job_reminders, "send_job_overdue_email", collect("overdue"))
    monkeypatch.setattr(job_emails, "can_deliver", lambda address: True)  # as with Mailpit, whatever .env says

    async def no_telegram(chat_id, message):
        return None

    monkeypatch.setattr(complaints_router, "send_message", no_telegram)
    monkeypatch.setattr(jobs_router, "send_message", no_telegram)
    try:
        with get_engine().begin() as conn:
            clean(conn)
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'lift') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
            for name, role, company_id, verified in (
                ("staff", "staff", None, True),
                ("newstaff", "staff", None, False),  # not verified yet: no office emails
                ("lift", "contractor", company, True),
            ):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, :v, :c)"),
                             {"e": name + DOMAIN, "p": hash_password(PASSWORD), "r": role, "v": verified,
                              "c": company_id})
    except OperationalError:
        pytest.skip("Database not running")
    yield {"sent": sent, "company": company}
    with get_engine().begin() as conn:
        clean(conn)


def login(name):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": name + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def assigned_ticket(db, staff, hours_ago=0, urgency="high"):
    """A sorted common-area ticket, assigned to the test company. Returns (ticket id, job id)."""
    ticket = staff.post("/complaints", json={"source": "phone", "text": SECRET_WORDS}).json()["id"]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET status = 'open', route = 'staff', location = 'common_area', "
                          "complaint_type = 'lift', urgency = :u, created_at = now() - make_interval(hours => :h), "
                          "sla_due_at = NULL WHERE id = :c"), {"u": urgency, "h": hours_ago, "c": ticket})
    assert staff.post(f"/complaints/{ticket}/assign", json={"company_id": db["company"]}).status_code == 200
    with get_engine().connect() as conn:
        job = conn.execute(text("SELECT id FROM jobs WHERE complaint_id = :c"), {"c": ticket}).scalar_one()
    return ticket, job


def of_kind(db, kind):
    return [(to, details) for k, to, details in db["sent"] if k == kind]


# ---------- the design ----------

def test_layout_escapes_everything_and_has_text_and_html():
    plain, html = mailer.layout("Job <b>FF-1</b>", ["Line <script>alert(1)</script>"],
                                [("Where", "A & B <i>")], ("Open", "https://x.test/jobs?a=1&b=2"), tone="emergency")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "A &amp; B &lt;i&gt;" in html and "<b>FF-1</b>" not in html
    assert 'href="https://x.test/jobs?a=1&amp;b=2"' in html
    assert "EMERGENCY".lower() in html.lower() and "#dc2626" in html  # red label
    assert "<style" not in html and "<img" not in html  # inline styles only, nothing loaded from the internet
    assert "Where:" in plain and "A & B <i>" in plain and "Open: https://x.test/jobs?a=1&b=2" in plain


def test_emails_go_out_as_text_plus_html(monkeypatch):
    messages = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs): ...
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def send_message(self, message): messages.append(message)

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    for name in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_TLS"):
        monkeypatch.delenv(name, raising=False)
    job_emails.send_new_job_email("lift@x.test", ticket="FF-000001", job_type="lift", urgency="emergency",
                                  where="Common area", due="1 Jan 2027, 09:00 AM (Malaysia time)")
    message = messages[0]
    assert message["Subject"] == "FixFlow AI: new job FF-000001 (emergency)"
    assert message.get_content_type() == "multipart/alternative"
    kinds = [part.get_content_type() for part in message.iter_parts()]
    assert kinds == ["text/plain", "text/html"]
    html = message.get_body(("html",)).get_content()
    assert "Open my jobs" in html and "/jobs" in html


def test_check_minutes(monkeypatch):
    for value, minutes in (("5", 5), ("0", 0), ("-3", 0), ("soon", 0)):
        monkeypatch.setenv("OVERDUE_CHECK_MINUTES", value)
        assert job_reminders.check_minutes() == minutes
    monkeypatch.delenv("OVERDUE_CHECK_MINUTES")
    assert job_reminders.check_minutes() == 5


# ---------- the contractor hears when the ticket is closed ----------

def test_closing_after_the_work_says_thank_you(db):
    staff, contractor = login("staff"), login("lift")
    ticket, job = assigned_ticket(db, staff)
    for step, note in (("accepted", None), ("in_progress", None), ("done", "Reset the lift")):
        contractor.post(f"/jobs/{job}/status", json={"status": step, "note": note})
    assert staff.post(f"/complaints/{ticket}/close").status_code == 200
    assert of_kind(db, "closed") == [("lift" + DOMAIN, {"ticket": f"FF-{ticket:06d}", "finished": True})]


def test_closing_before_the_work_cancels_the_job(db):
    staff = login("staff")
    ticket, _ = assigned_ticket(db, staff)
    assert staff.post(f"/complaints/{ticket}/close").status_code == 200
    assert of_kind(db, "closed") == [("lift" + DOMAIN, {"ticket": f"FF-{ticket:06d}", "finished": False})]


def test_closing_a_ticket_without_a_job_emails_nobody(db):
    staff = login("staff")
    ticket = staff.post("/complaints", json={"source": "phone", "text": SECRET_WORDS}).json()["id"]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET status = 'open' WHERE id = :c"), {"c": ticket})
    assert staff.post(f"/complaints/{ticket}/close").status_code == 200
    assert of_kind(db, "closed") == []


# ---------- the office hears every contractor step ----------

def test_the_assigning_staff_member_hears_every_step(db):
    staff, contractor = login("staff"), login("lift")
    ticket, job = assigned_ticket(db, staff)
    for step, note in (("accepted", None), ("in_progress", None), ("done", "Reset the lift")):
        assert contractor.post(f"/jobs/{job}/status", json={"status": step, "note": note}).status_code == 200
    steps = of_kind(db, "step")
    assert [to for to, _ in steps] == ["staff" + DOMAIN] * 3
    assert [d["step"] for _, d in steps] == ["accepted", "in_progress", "done"]
    assert steps[2][1]["note"] == "Reset the lift" and steps[0][1]["note"] is None
    assert steps[0][1]["company"] == COMPANY and steps[0][1]["link"].endswith(f"/complaints/{ticket}")
    assert "Ahmad" not in str(steps) and "012" not in str(steps)  # no resident words


def test_no_office_email_to_an_unverified_address(db):
    staff, contractor = login("staff"), login("lift")
    ticket, job = assigned_ticket(db, staff)
    with get_engine().begin() as conn:  # as if the unverified colleague had assigned it
        conn.execute(text("UPDATE jobs SET assigned_by = (SELECT id FROM staff_users WHERE email = :e) WHERE id = :j"),
                     {"e": "newstaff" + DOMAIN, "j": job})
    assert contractor.post(f"/jobs/{job}/status", json={"status": "accepted"}).status_code == 200
    assert of_kind(db, "step") == []


def test_a_mail_error_never_undoes_a_step(db, monkeypatch):
    def broken(to, **details):
        raise OSError("SMTP down")

    monkeypatch.setattr(jobs_router, "send_job_step_email", broken)
    staff, contractor = login("staff"), login("lift")
    _, job = assigned_ticket(db, staff)
    assert contractor.post(f"/jobs/{job}/status", json={"status": "accepted"}).status_code == 200
    assert next(j for j in contractor.get("/jobs").json() if j["id"] == job)["status"] == "accepted"


# ---------- overdue reminder ----------

def test_an_overdue_job_is_emailed_once_to_the_company_and_the_office(db):
    staff = login("staff")
    late_ticket, late = assigned_ticket(db, staff, hours_ago=30)  # high = 24 hours
    _, on_time = assigned_ticket(db, staff, hours_ago=1)
    assert job_reminders.send_overdue_reminders(only=[late, on_time]) == 1
    overdue = of_kind(db, "overdue")
    assert sorted(to for to, _ in overdue) == ["lift" + DOMAIN, "staff" + DOMAIN]
    office = next(d for to, d in overdue if to == "staff" + DOMAIN)
    contractor = next(d for to, d in overdue if to == "lift" + DOMAIN)
    assert office["office_link"].endswith(f"/complaints/{late_ticket}") and "office_link" not in contractor
    assert contractor["ticket"] == f"FF-{late_ticket:06d}" and "(Malaysia time)" in contractor["due"]
    assert "Ahmad" not in str(overdue)
    assert job_reminders.send_overdue_reminders(only=[late, on_time]) == 0  # never twice
    assert len(of_kind(db, "overdue")) == 2


def test_done_or_closed_jobs_are_never_overdue(db):
    staff, contractor = login("staff"), login("lift")
    _, done = assigned_ticket(db, staff, hours_ago=30)
    for step, note in (("accepted", None), ("in_progress", None), ("done", "Fixed")):
        contractor.post(f"/jobs/{done}/status", json={"status": step, "note": note})
    closed_ticket, closed = assigned_ticket(db, staff, hours_ago=30)
    staff.post(f"/complaints/{closed_ticket}/close")
    assert job_reminders.send_overdue_reminders(only=[done, closed]) == 0
    assert of_kind(db, "overdue") == []


def test_the_overdue_time_follows_the_saved_due_time(db):
    staff = login("staff")
    ticket, job = assigned_ticket(db, staff, hours_ago=1, urgency="low")  # 168 hours: not late by the urgency...
    with get_engine().begin() as conn:  # ...but the saved due time (e.g. a raised urgency) has passed
        conn.execute(text("UPDATE complaints SET sla_due_at = now() - interval '5 minutes' WHERE id = :c"),
                     {"c": ticket})
    assert job_reminders.send_overdue_reminders(only=[job]) == 1
    later = datetime.now(UTC) + timedelta(days=30)
    assert job_reminders.send_overdue_reminders(now=later, only=[job]) == 0
