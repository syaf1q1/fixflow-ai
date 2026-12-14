"""NFR-09 / PDPA: closed complaints are deleted 12 months after closing; open ones never.

Uses the Docker database (skipped if it is down). A test resident, staff login and company are made and removed.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import photos, retention
from app.db import get_engine

RESIDENT = 900000096
UNIT = "B-12-04"
STAFF = "retention@test-retention.fixflow.test"
COMPANY = "Retention Test Electrical Sdn Bhd"


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    t = {"t": RESIDENT}
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), t)
    conn.execute(text(f"DELETE FROM jobs WHERE complaint_id IN ({mine})"), t)
    conn.execute(text(f"DELETE FROM ai_runs WHERE complaint_id IN ({mine})"), t)
    conn.execute(text("DELETE FROM ai_runs WHERE complaint_id IS NULL AND model = 'retention-test'"))
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), t)
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), t)
    conn.execute(text("DELETE FROM staff_users WHERE email = :e"), {"e": STAFF})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(photos, "UPLOAD_DIR", tmp_path)
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                              "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": RESIDENT, "u": UNIT})
    except OperationalError:
        pytest.skip("Database not running")
    yield tmp_path
    with get_engine().begin() as conn:
        clean(conn)


def add_ticket(status, closed_months_ago=None, created_months_ago=0, photo=None):
    with get_engine().begin() as conn:
        return conn.execute(text(
            "INSERT INTO complaints (resident_id, text, status, photo_path, created_at, closed_at) "
            "SELECT id, 'Retention test ticket', :s, :p, now() - make_interval(months => :c), "
            "now() - make_interval(months => CAST(:closed AS int)) "
            "FROM residents WHERE telegram_user_id = :t RETURNING id"),
            {"s": status, "p": photo, "c": created_months_ago, "closed": closed_months_ago, "t": RESIDENT},
        ).scalar_one()


def exists(complaint_id):
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT count(*) FROM complaints WHERE id = :c"), {"c": complaint_id}).scalar_one() == 1


def test_only_tickets_closed_more_than_12_months_ago_are_found(db):
    old_closed = add_ticket("closed", closed_months_ago=13, created_months_ago=14)
    old_rejected = add_ticket("rejected", closed_months_ago=13, created_months_ago=13)
    old_auto = add_ticket("auto_replied", closed_months_ago=12, created_months_ago=12)  # exactly 12 = older than
    recent = add_ticket("closed", closed_months_ago=11, created_months_ago=13)
    still_open = add_ticket("open", created_months_ago=30)  # very old but never closed: must stay
    found = retention.run(delete=False).complaint_ids
    assert {old_closed, old_rejected}.issubset(found)
    assert recent not in found and still_open not in found
    assert all(exists(i) for i in (old_closed, old_rejected, old_auto, recent, still_open))  # dry run changes nothing


def test_delete_removes_the_ticket_its_timeline_job_and_photos(db):
    complaint_photo = photos.save_photo(b"\xff\xd8\xff" + b"0" * 100)
    job_photo = photos.save_photo(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
    old = add_ticket("closed", closed_months_ago=13, created_months_ago=14, photo=complaint_photo)
    keep = add_ticket("closed", closed_months_ago=2, created_months_ago=3)
    with get_engine().begin() as conn:
        staff = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                  "VALUES (:e, 'x', 'staff', true) RETURNING id"), {"e": STAFF}).scalar_one()
        company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'electrical') "
                                    "RETURNING id"), {"n": COMPANY}).scalar_one()
        for complaint_id in (old, keep):
            conn.execute(text("INSERT INTO complaint_events (complaint_id, actor_type, event) "
                              "VALUES (:c, 'system', 'created')"), {"c": complaint_id})
        conn.execute(text("INSERT INTO jobs (complaint_id, company_id, assigned_by, status, photo_path) "
                          "VALUES (:c, :co, :s, 'verified', :p)"), {"c": old, "co": company, "s": staff, "p": job_photo})
        conn.execute(text("INSERT INTO ai_runs (complaint_id, step, model, ok, cost_usd) "
                          "VALUES (:c, 'classify', 'retention-test', true, 0.0003)"), {"c": old})
    others = set(retention.run(delete=False).complaint_ids) - {old}
    if others:  # never delete real tickets from a test
        pytest.skip(f"{len(others)} real tickets are older than 12 months: run python -m app.retention instead")
    result = retention.run(delete=True)
    assert old in result.complaint_ids and keep not in result.complaint_ids
    assert not exists(old) and exists(keep)
    assert not (db / complaint_photo).exists() and not (db / job_photo).exists()
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM complaint_events WHERE complaint_id = :c"), {"c": old}).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM complaint_events WHERE complaint_id = :c"), {"c": keep}).scalar_one() == 1
        assert conn.execute(text("SELECT count(*) FROM jobs WHERE complaint_id = :c"), {"c": old}).scalar_one() == 0
        # The AI cost row is kept for the cost report, but no longer points at the deleted ticket.
        assert conn.execute(text("SELECT count(*) FROM ai_runs WHERE model = 'retention-test' AND complaint_id IS NULL")
                            ).scalar_one() == 1
        last = conn.execute(text("SELECT actor_type, action, target FROM audit_log "
                                 "WHERE action = 'retention_delete' ORDER BY id DESC LIMIT 1")).one()
        assert (last.actor_type, last.action) == ("system", "retention_delete")
        assert last.target == "complaints:1"
    with get_engine().begin() as conn:  # remove this test's audit row only
        conn.execute(text("DELETE FROM audit_log WHERE id = (SELECT max(id) FROM audit_log WHERE action = 'retention_delete')"))


def test_months_can_be_set_but_defaults_to_12(monkeypatch):
    monkeypatch.delenv("RETENTION_MONTHS", raising=False)
    assert retention.retention_months() == 12
    monkeypatch.setenv("RETENTION_MONTHS", "24")
    assert retention.retention_months() == 24
