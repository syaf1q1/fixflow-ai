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
    from app import fees  # FR-41: fee reminder emails (test_fees.py captures them itself)

    monkeypatch.setattr(fees, "send_email", lambda *args, **kwargs: None)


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
    except OperationalError:
        yield  # no database: the database tests skip themselves
        return
    yield
    with get_engine().begin() as conn:
        conn.execute(text(_CLEAN), {"first": first})
