"""Improvement guide items 5 and 7: maintenance fees (FR-40) and billing reminders (FR-41).

Guide test (item 5): 200 units at RM 250 = RM 50,000 billed; 170 paid = RM 42,500 collected; 30 unpaid = RM 7,500
outstanding (85 %). Record RM 100 against one unpaid RM 250 invoice: it is "partial" with RM 150 left and the
property's outstanding balance falls to RM 7,400.
Guide test (item 7): one invoice is settled before 8 AM, another is partly paid. The reminder runs twice: only the
second unit gets ONE reminder for its remaining balance.
Uses months in 2030 so real invoices are never touched; everything made here is removed afterwards.
"""

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import fees
from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

DOMAIN = "@test-fees.fixflow.test"
PASSWORD = "Test-Password-2026"
MONTHS = (date(2030, 1, 1), date(2030, 2, 1))
MY = timezone(timedelta(hours=8))


def clean(conn):
    invoices = "SELECT id FROM fee_invoices WHERE period = ANY(:p)"
    for table in ("fee_reminders", "fee_payments"):
        conn.execute(text(f"DELETE FROM {table} WHERE invoice_id IN ({invoices})"), {"p": list(MONTHS)})
    conn.execute(text("DELETE FROM fee_invoices WHERE period = ANY(:p)"), {"p": list(MONTHS)})
    conn.execute(text("UPDATE units SET billing_email = NULL WHERE billing_email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def world(monkeypatch):
    sent = []
    monkeypatch.setattr(fees, "send_email", lambda to, subject, body, html=None: sent.append((to, subject, body)))
    monkeypatch.setattr(fees, "can_deliver", lambda address: address.endswith(DOMAIN))
    try:
        with get_engine().begin() as conn:
            clean(conn)
            saved = conn.execute(text("SELECT monthly_fee_rm, reminder_day, cutoff_day, followup_hour "
                                      "FROM fee_settings WHERE id = 1")).first()
            conn.execute(text("UPDATE fee_settings SET monthly_fee_rm = 250, reminder_day = 25, cutoff_day = 28, "
                              "followup_hour = 8 WHERE id = 1"))
            for role in ("staff", "admin", "contractor"):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified, company_id) "
                                  "VALUES (:e, :p, :r, true, CASE WHEN :c THEN (SELECT min(id) FROM contractor_companies) END)"),
                             {"e": role + DOMAIN, "p": hash_password(PASSWORD), "r": role, "c": role == "contractor"})
    except OperationalError:
        pytest.skip("Database not running")
    clients = {}
    for role in ("staff", "admin", "contractor"):
        client = TestClient(app)
        assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
        clients[role] = client
    yield {**clients, "sent": sent}
    with get_engine().begin() as conn:
        clean(conn)
        conn.execute(text("UPDATE fee_settings SET monthly_fee_rm = :f, reminder_day = :r, cutoff_day = :c, "
                          "followup_hour = :h WHERE id = 1"),
                     {"f": saved.monthly_fee_rm, "r": saved.reminder_day, "c": saved.cutoff_day, "h": saved.followup_hour})


def test_guide_december_style_collection_example(world):
    staff = world["staff"]
    assert staff.post("/fees/issue", json={"period": "2030-01"}).json()["invoices_made"] == 200
    assert staff.post("/fees/issue", json={"period": "2030-01"}).json()["invoices_made"] == 0  # never twice
    with get_engine().begin() as conn:  # 170 units pay in full (the first 170 by unit number)
        conn.execute(text(
            "INSERT INTO fee_payments (invoice_id, amount_rm, paid_on, method, recorded_by) "
            "SELECT i.id, i.amount_rm, '2030-01-10', 'transfer', (SELECT id FROM staff_users WHERE email = :e) "
            "FROM fee_invoices i JOIN units u ON u.id = i.unit_id WHERE i.period = '2030-01-01' "
            "ORDER BY u.unit_no LIMIT 170"), {"e": "staff" + DOMAIN})
    before = staff.get("/fees/summary", params={"period": "2030-01"}).json()
    assert (before["units_billed"], before["billed_rm"], before["collected_rm"], before["outstanding_rm"]) == \
        (200, "50000.00", "42500.00", "7500.00")
    assert before["collection_rate"] == 85 and (before["paid"], before["partial"], before["unpaid"]) == (170, 0, 30)
    unpaid = staff.get("/fees/invoices", params={"period": "2030-01", "status": "unpaid"}).json()
    assert unpaid["total"] == 30
    one = unpaid["items"][0]
    paid = staff.post(f"/fees/invoices/{one['id']}/payments",
                      json={"amount_rm": "100.00", "paid_on": "2030-01-15" if date.today() >= date(2030, 1, 15)
                            else date.today().isoformat(), "method": "cash", "reference": "OR-0001"}).json()
    assert paid["status"] == "partial" and paid["balance_rm"] == "150.00"
    after = staff.get("/fees/summary", params={"period": "2030-01"}).json()
    assert after["outstanding_rm"] == "7400.00" and after["partial"] == 1
    # More than the balance is refused; the CSV has the block totals and all 200 units.
    too_much = staff.post(f"/fees/invoices/{one['id']}/payments",
                          json={"amount_rm": "150.01", "paid_on": date.today().isoformat(), "method": "cash"})
    assert too_much.status_code == 422
    report = staff.get("/fees/export.csv", params={"period": "2030-01"}).text.lstrip("﻿").splitlines()
    assert report[0].startswith("FixFlow AI") and any(line.startswith("All,200,50000.00,42600.00,7400.00") for line in report)
    assert len([line for line in report if line[:2] in ("A-", "B-")]) == 200


def test_guide_reminders_go_once_and_only_to_what_is_still_owed(world):
    staff = world["staff"]
    staff.post("/fees/issue", json={"period": "2030-02"})
    with get_engine().begin() as conn:
        rows = conn.execute(text("SELECT i.id, u.unit_no FROM fee_invoices i JOIN units u ON u.id = i.unit_id "
                                 "WHERE i.period = '2030-02-01' ORDER BY u.unit_no LIMIT 2")).all()
    (settled, settled_unit), (partly, partly_unit) = rows
    for unit, who in ((settled_unit, "settled"), (partly_unit, "partly")):
        assert staff.post(f"/fees/units/{unit}/billing-email", json={"billing_email": who + DOMAIN}).status_code == 200
    with get_engine().begin() as conn:
        conn.execute(text("INSERT INTO fee_payments (invoice_id, amount_rm, paid_on, method, recorded_by) VALUES "
                          "(:a, 250, '2030-03-01', 'cash', (SELECT id FROM staff_users WHERE email = :e)), "
                          "(:b, 100, '2030-02-20', 'cash', (SELECT id FROM staff_users WHERE email = :e))"),
                     {"a": settled, "b": partly, "e": "staff" + DOMAIN})  # the first one pays at 7 AM on the 1st
    eight_am = datetime(2030, 3, 1, 8, 0, tzinfo=MY)  # cutoff 28 Feb, follow-up the next day at 8 AM
    first = fees.run_reminders(now=eight_am, only=[settled, partly])
    second = fees.run_reminders(now=eight_am + timedelta(hours=1), only=[settled, partly])
    assert first["sent"] == 1 and second["sent"] == 0
    ((to, subject, body),) = world["sent"]
    assert to == "partly" + DOMAIN and "overdue" in subject and "RM 150.00" in body and partly_unit in body


def test_due_soon_failed_emails_are_retried_and_settings_are_checked(world, monkeypatch):
    staff, admin = world["staff"], world["admin"]
    staff.post("/fees/issue", json={"period": "2030-02"})
    with get_engine().begin() as conn:
        invoice, unit = conn.execute(text("SELECT i.id, u.unit_no FROM fee_invoices i JOIN units u ON u.id = i.unit_id "
                                          "WHERE i.period = '2030-02-01' ORDER BY u.unit_no LIMIT 1")).first()
    staff.post(f"/fees/units/{unit}/billing-email", json={"billing_email": "owner" + DOMAIN})
    on_25th = datetime(2030, 2, 25, 9, 0, tzinfo=MY)

    def broken(*args, **kwargs):
        raise OSError("SMTP down")

    monkeypatch.setattr(fees, "send_email", broken)
    assert fees.run_reminders(now=on_25th, only=[invoice]) == {"sent": 0, "failed": 1, "no_email": 0}
    monkeypatch.setattr(fees, "send_email", lambda to, subject, body, html=None: world["sent"].append(subject))
    assert fees.run_reminders(now=on_25th + timedelta(hours=1), only=[invoice])["sent"] == 1  # tried again
    assert fees.run_reminders(now=on_25th + timedelta(hours=2), only=[invoice])["sent"] == 0
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT status, attempts FROM fee_reminders WHERE invoice_id = :i"),
                            {"i": invoice}).one() == ("sent", 2)
    good = {"monthly_fee_rm": "250.00", "reminder_day": 25, "cutoff_day": 28, "followup_hour": 8}
    assert staff.post("/fees/settings", json=good).status_code == 403  # admin only
    assert admin.post("/fees/settings", json={**good, "cutoff_day": 30}).status_code == 422  # every month has it
    assert admin.post("/fees/settings", json={**good, "reminder_day": 28, "cutoff_day": 20}).status_code == 422
    assert admin.post("/fees/settings", json=good).status_code == 200
    assert staff.get("/fees/summary", params={"period": "2030-13"}).status_code == 422
    assert staff.post("/fees/units/A-01-01/billing-email", json={"billing_email": "not-an-email"}).status_code == 422
    assert world["contractor"].get("/fees/summary", params={"period": "2030-02"}).status_code == 403
    assert TestClient(app).post("/fees/issue", json={"period": "2030-02"}).status_code == 401
