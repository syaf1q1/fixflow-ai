"""/staff (move your own auto-replied ticket to staff) and /renovate (form + code date checks, FR-26).

Uses the Docker database (skipped if it is down). Test residents and their data are deleted afterwards.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bot.handlers import MESSAGES, parse_date, parse_renovation, reply_for, ticket_no
from app.db import get_engine

RESIDENT_A, RESIDENT_B = 900000021, 900000022  # fake Telegram user ids
UNITS = {RESIDENT_A: "B-18-01", RESIDENT_B: "B-18-02"}


def clean(conn):
    ids = {"a": RESIDENT_A, "b": RESIDENT_B}
    mine = "SELECT id FROM residents WHERE telegram_user_id IN (:a, :b)"
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN "
                      f"(SELECT id FROM complaints WHERE resident_id IN ({mine}))"), ids)
    conn.execute(text(f"DELETE FROM complaints WHERE resident_id IN ({mine})"), ids)
    conn.execute(text(f"DELETE FROM renovation_applications WHERE resident_id IN ({mine})"), ids)
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b)"), ids)


@pytest.fixture
def conn():
    try:
        engine = get_engine()
        with engine.connect() as check:
            check.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("Database not running")
    with engine.begin() as c:
        clean(c)
        for telegram_id, unit_no in UNITS.items():
            c.execute(
                text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                     "SELECT id, :t, :t FROM units WHERE unit_no = :u"),
                {"t": telegram_id, "u": unit_no},
            )
    with engine.begin() as c:
        yield c
    with engine.begin() as c:
        clean(c)


def send(conn, telegram_id, message):
    return reply_for(conn, telegram_id, telegram_id, message)


def new_ticket(conn, telegram_id, status):
    send(conn, telegram_id, "Boleh pasang kipas di balkoni? / Can I install a fan on the balcony?")
    complaint_id = conn.execute(
        text("SELECT max(c.id) FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"),
        {"t": telegram_id},
    ).scalar_one()
    conn.execute(text("UPDATE complaints SET status = :s WHERE id = :c"), {"s": status, "c": complaint_id})
    return complaint_id


# ---------- /staff ----------

def test_staff_moves_your_own_auto_replied_ticket_to_staff(conn):
    complaint_id = new_ticket(conn, RESIDENT_A, "auto_replied")
    ticket = ticket_no(complaint_id)
    assert send(conn, RESIDENT_A, f"/staff {ticket}") == MESSAGES["sent_to_staff"].format(ticket=ticket)
    row = conn.execute(text("SELECT status, route, route_reasons, sla_due_at FROM complaints WHERE id = :c"),
                       {"c": complaint_id}).one()
    assert row.status == "open" and row.route == "staff"
    assert "Resident asked for staff (/staff)" in row.route_reasons and row.sla_due_at is not None
    # A second /staff on the same ticket changes nothing.
    assert send(conn, RESIDENT_A, f"/staff {ticket}") == MESSAGES["already_with_staff"].format(ticket=ticket)


def test_staff_cannot_touch_another_residents_ticket(conn):
    complaint_id = new_ticket(conn, RESIDENT_A, "auto_replied")
    ticket = ticket_no(complaint_id)
    assert send(conn, RESIDENT_B, f"/staff {ticket}") == MESSAGES["ticket_not_found"].format(ticket=ticket)
    status = conn.execute(text("SELECT status FROM complaints WHERE id = :c"), {"c": complaint_id}).scalar_one()
    assert status == "auto_replied"


def test_staff_needs_a_ticket_number(conn):
    assert send(conn, RESIDENT_A, "/staff") == MESSAGES["staff_usage"]
    assert send(conn, RESIDENT_A, "/staff please") == MESSAGES["staff_usage"]


# ---------- /renovate ----------

def form(start: date, end: date, workers="3", contractor="Contoh Renovation Sdn Bhd"):
    return (
        "/renovate\n"
        "Kerja / Work: Tukar jubin dapur / retile the kitchen\n"
        f"Kontraktor / Contractor: {contractor}\n"
        f"Mula / Start: {start:%d/%m/%Y}\n"
        f"Tamat / End: {end:%d/%m/%Y}\n"
        f"Pekerja / Workers: {workers}"
    )


def test_parse_form_and_dates():
    fields = parse_renovation("/renovate\nWork: paint\nKontraktor: ABC\nStart: 05/01/2027\nnonsense line")
    assert fields == {"work": "paint", "contractor": "ABC", "start": "05/01/2027"}
    assert parse_date("05/01/2027") == parse_date("5-1-2027") == parse_date("2027-01-05") == date(2027, 1, 5)
    assert parse_date("next week") is None


def test_renovate_alone_sends_the_form(conn):
    assert send(conn, RESIDENT_A, "/renovate") == MESSAGES["renovate_start"]


def test_good_application_is_saved_for_approval(conn):
    start = date.today() + timedelta(days=10)
    reply = send(conn, RESIDENT_A, form(start, start + timedelta(days=14)))
    row = conn.execute(
        text("SELECT a.id, a.status, a.workers, a.code_problems, u.unit_no FROM renovation_applications a "
             "JOIN units u ON u.id = a.unit_id JOIN residents r ON r.id = a.resident_id WHERE r.telegram_user_id = :t"),
        {"t": RESIDENT_A},
    ).one()
    assert f"RN-{row.id:06d}" in reply
    assert row.status == "waiting_approval" and row.workers == 3 and row.unit_no == "B-18-01" and row.code_problems == []


def test_code_checks_refuse_bad_dates_and_too_many_workers(conn):
    soon = date.today() + timedelta(days=2)
    reply = send(conn, RESIDENT_A, form(soon, soon + timedelta(days=200), workers="15"))
    assert "Rule 1.2" in reply and "Rule 1.5" in reply and "Rule 1.4" in reply
    later = date.today() + timedelta(days=10)
    assert "end date is before" in send(conn, RESIDENT_A, form(later, later - timedelta(days=1)))
    count = conn.execute(
        text("SELECT count(*) FROM renovation_applications a JOIN residents r ON r.id = a.resident_id "
             "WHERE r.telegram_user_id = :t"),
        {"t": RESIDENT_A},
    ).scalar_one()
    assert count == 0  # nothing saved until the owner fixes it


def test_missing_fields_are_named(conn):
    reply = send(conn, RESIDENT_A, "/renovate\nWork: paint the bedroom\nWorkers: three")
    assert "Kontraktor / Contractor" in reply and "Mula / Start" in reply and "Pekerja / Workers" in reply


def test_form_still_works_when_the_bots_instructions_were_copied_too(conn):
    start = date.today() + timedelta(days=10)
    message = MESSAGES["renovate_start"].split("/renovate")[0] + form(start, start + timedelta(days=5))
    assert "RN-" in send(conn, RESIDENT_A, message)
    complaints = conn.execute(
        text("SELECT count(*) FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"),
        {"t": RESIDENT_A},
    ).scalar_one()
    assert complaints == 0  # not saved as a complaint
