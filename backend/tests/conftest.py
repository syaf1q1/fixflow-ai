"""Shared pytest set-up.

The API and bot tests create fake residents and staff accounts and delete them afterwards, but the audit rows they
caused would stay behind as "Resident (unknown)" / "deleted account" in the admin Audit log page. After the test run,
this removes only the audit rows written DURING the run whose resident or account no longer exists (plus failed
registrations, which the tests make on purpose). Rows from before the run, and rows by real users, are kept.
"""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

# The overdue job check (app/job_reminders.py) never runs on its own during tests, even when a test starts the app.
os.environ["OVERDUE_CHECK_MINUTES"] = "0"

from app.db import get_engine  # noqa: E402 - after the setting above
from app.routers import complaints as complaints_router  # noqa: E402
from app.routers import jobs as jobs_router  # noqa: E402


@pytest.fixture(autouse=True)
def no_real_job_emails(monkeypatch):
    """Assigning a contractor emails the company (Day 7). Tests never send real email; test_job_alerts checks it."""
    monkeypatch.setattr(complaints_router, "send_new_job_email", lambda to, **job: None)
    # FR-32: closed / cancelled emails and the office's step emails (test_job_emails.py checks them)
    monkeypatch.setattr(complaints_router, "send_job_closed_email", lambda to, **job: None)
    monkeypatch.setattr(jobs_router, "send_job_step_email", lambda to, **job: None)
    # FR-37: escalation and "you are responsible" emails (test_office.py captures them itself)
    from app import escalation

    monkeypatch.setattr(escalation, "send_email", lambda *args, **kwargs: None)
    from app import maintenance  # FR-39: "new job" emails for scheduled visits

    monkeypatch.setattr(maintenance, "send_new_job_email", lambda to, **job: None)
    # FR-44/45: the older tests make staff and admin accounts with SQL and no property_access row. Treat such one as
    # Residensi-only (property 1), the same as the migration does for real accounts. test_properties.py gives
    # access explicitly and checks the real rules.
    from app import properties

    real_allowed = properties.allowed_properties

    def allowed(conn, user):  # noqa: ANN001, ANN202
        found = real_allowed(conn, user)
        if found or user.role not in ("staff", "admin"):  # FR-45: JMB admins are per property too
            return found
        has_rows = conn.execute(text("SELECT 1 FROM property_access WHERE staff_id = :u"), {"u": user.id}).scalar()
        return found if has_rows else [1]

    monkeypatch.setattr(properties, "allowed_properties", allowed)
    # FR-45: the older tests make panel companies with SQL and no contract rows. Treat a company with NO
    # company_properties row at all as contracted everywhere; test_management.py checks the real rule.
    monkeypatch.setattr(complaints_router, "CONTRACTED", complaints_router.CONTRACTED.replace(
        "c.active AND EXISTS", "c.active AND (NOT EXISTS (SELECT 1 FROM company_properties x WHERE x.company_id = c.id) "
        "OR EXISTS", 1).replace("AND cp.property_id = :p) ", "AND cp.property_id = :p)) ", 1))
    from app import fees  # FR-41: fee reminder emails (test_fees.py captures them itself)

    monkeypatch.setattr(fees, "send_email", lambda *args, **kwargs: None)


@pytest.fixture(autouse=True)
def no_real_telegram(monkeypatch):
    """Tests never reach the real Telegram (the .env on a laptop has the real bot token). Tests that check what is
    sent replace send_message / send_keyboard / send_typing themselves; anything they forget goes nowhere."""
    from app.bot import handlers

    async def nothing(*args, **kwargs):
        return None

    for name in ("send_message", "send_keyboard", "send_typing"):
        monkeypatch.setattr(handlers, name, nothing)
    from app.routers import announcements  # Day 11: holiday notices and scheduled announcements also send

    monkeypatch.setattr(announcements, "send_message", nothing)


@pytest.fixture(autouse=True)
def no_real_calendar_or_translation(monkeypatch):
    """FR-51/52: tests never reach Composio (Google Calendar, Gmail) or the real translator. test_booking_sync and
    test_languages put their own fakes in; everywhere else bookings are not synced and nothing is translated."""
    from app import booking_sync
    from app.ai import translate
    from app.bot import handlers

    def no_composio(slug, arguments, version):
        raise AssertionError("a test tried to call Composio")

    monkeypatch.setattr(booking_sync, "execute", no_composio)
    # The booking assistant's scripted test conversations are not real AI calls: keep them out of ai_runs (the Stats
    # page counts those rows). test_ai_classify checks the logging itself.
    from app.ai import booking_agent

    monkeypatch.setattr(booking_agent, "_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(booking_sync, "sync_booking", lambda booking_id: {})
    monkeypatch.setattr(booking_sync, "sync_resident", lambda resident_id: 0)
    monkeypatch.setattr(booking_sync, "after_phone_linked", lambda resident_id: 0)
    monkeypatch.setattr(handlers, "sync_bookings_of", lambda telegram_user_id: None)
    monkeypatch.setattr(translate, "translate_chat", lambda message_text, target: (None, None))


@pytest.fixture(autouse=True)
def no_same_problem_search(monkeypatch):
    """The same-problem step (Day 7) would find real open tickets and ask the real AI. Tests that need it
    (test_same_problem) give their own candidates; everywhere else there are none."""
    from app.ai import graph

    monkeypatch.setattr(graph, "candidates_for", lambda complaint_id, complaint_type: (None, []))

_CLEAN = """
DELETE FROM audit_log a
WHERE a.id > :first
  AND (
    (a.actor_type = 'resident' AND a.actor_id IS NOT NULL
     AND NOT EXISTS (SELECT 1 FROM residents r WHERE r.id = a.actor_id))
    OR (a.actor_type IN ('staff', 'contractor', 'admin') AND a.actor_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM staff_users s WHERE s.id = a.actor_id))
    OR (a.actor_type = 'resident' AND a.actor_id IS NULL AND a.action = 'register_failed')
    OR (a.actor_type = 'system' AND a.action = 'login_failed' AND a.target = 'unknown_email')
  )
"""


@pytest.fixture(scope="session", autouse=True)
def remove_test_audit_rows():
    try:
        with get_engine().begin() as conn:
            first = conn.execute(text("SELECT COALESCE(max(id), 0) FROM audit_log")).scalar_one()
            first_notice = conn.execute(text("SELECT COALESCE(max(id), 0) FROM notifications")).scalar_one()
    except OperationalError:
        yield  # no database: the database tests skip themselves
        return
    yield
    with get_engine().begin() as conn:
        conn.execute(text(_CLEAN), {"first": first})
        # FR-57: the test tickets' emergency/escalation notifications must not reach the real HQ bell
        conn.execute(text("DELETE FROM notifications WHERE id > :n"), {"n": first_notice})
