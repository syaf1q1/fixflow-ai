"""FR-02, FR-04, NFR-01, NFR-03: complaints get a ticket number; /status shows only your own tickets.

Uses the Docker database (skipped if it is down). Test residents and their tickets are deleted afterwards.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bot.handlers import MESSAGES, reply_for, ticket_no
from app.db import get_engine

RESIDENT_A, RESIDENT_B = 900000011, 900000012  # fake Telegram user ids
UNITS = {RESIDENT_A: "B-19-01", RESIDENT_B: "B-19-02"}


def clean(conn):
    ids = {"a": RESIDENT_A, "b": RESIDENT_B}
    owned = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id IN (:a, :b)"
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({owned})"), ids)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({owned})"), ids)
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


def test_complaint_gets_a_ticket_number_and_is_saved(conn):
    reply = send(conn, RESIDENT_A, "Lampu koridor tingkat 19 rosak / corridor light broken")
    row = conn.execute(
        text("SELECT c.id, c.status FROM complaints c JOIN residents r ON r.id = c.resident_id "
             "WHERE r.telegram_user_id = :t"),
        {"t": RESIDENT_A},
    ).one()
    assert reply == MESSAGES["received"].format(ticket=ticket_no(row.id))
    assert row.status == "new"
    events = conn.execute(text("SELECT event FROM complaint_events WHERE complaint_id = :c"), {"c": row.id}).scalars()
    assert list(events) == ["created"]


def test_status_shows_only_your_own_tickets(conn):
    assert send(conn, RESIDENT_A, "/status") == MESSAGES["no_tickets"]
    send(conn, RESIDENT_A, "Paip bocor di lobi / pipe leaking in the lobby")
    send(conn, RESIDENT_B, "Bunyi bising dari unit sebelah / noise from next door")

    status_a = send(conn, RESIDENT_A, "/status")
    status_b = send(conn, RESIDENT_B, "/status")
    assert "pipe leaking" in status_a and "noise" not in status_a
    assert "noise" in status_b and "pipe leaking" not in status_b
    assert "B-19-01" in status_a


def test_too_long_text_is_refused_and_not_saved(conn):
    assert send(conn, RESIDENT_A, "x" * 2001) == MESSAGES["too_long"].format(limit=2000)
    assert send(conn, RESIDENT_A, "/status") == MESSAGES["no_tickets"]


def test_unknown_command_and_empty_message_are_not_complaints(conn):
    assert send(conn, RESIDENT_A, "/hello") == MESSAGES["help"]
    assert send(conn, RESIDENT_A, "") == MESSAGES["text_only"]
    assert send(conn, RESIDENT_A, "/status") == MESSAGES["no_tickets"]