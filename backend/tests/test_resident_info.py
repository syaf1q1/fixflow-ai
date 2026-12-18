"""FR-49: /fees, /contact, /announcements in Telegram, services a property switched off, and announcements sent
from the website. Uses the Docker database (skipped if down). Everything made here is removed; Telegram is faked."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bot.handlers import reply_for
from app.db import get_engine
from app.main import app
from app.routers import announcements as announce_routes
from app.security.passwords import hash_password

DOMAIN = "@test-info.fixflow.test"
PASSWORD = "Test-Password-2026"
TG, OTHER = 900000221, 900000222
PERIOD = date(2031, 1, 1)
TITLE = "Test water cut FR49"


def clean(conn):
    conn.execute(text("DELETE FROM fee_invoices WHERE period = :d"), {"d": PERIOD})
    conn.execute(text("DELETE FROM announcements WHERE title = :t"), {"t": TITLE})
    conn.execute(text("UPDATE properties SET guardhouse_phone = '03-0000 0000' WHERE id = 1"))
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b)"), {"a": TG, "b": OTHER})
    conn.execute(text("DELETE FROM property_access WHERE staff_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM audit_log WHERE actor_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def world():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            saved = conn.execute(text("SELECT service_code, enabled FROM property_services WHERE property_id = 1 "
                                      "AND service_code IN ('renovation', 'facilities_booking', 'fees')")).all()
            terrace = conn.execute(text("SELECT id FROM properties WHERE code = 'BUNGA-RAYA'")).scalar_one()
            for tg, prop in ((TG, 1), (OTHER, terrace)):
                conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) SELECT id, :t, :t "
                                  "FROM units WHERE property_id = :p ORDER BY id LIMIT 1 OFFSET 41"), {"t": tg, "p": prop})
            conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) VALUES "
                              "(:e, :p, 'admin', true)"), {"e": "office" + DOMAIN, "p": hash_password(PASSWORD)})
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) SELECT id, 1 FROM staff_users "
                              "WHERE email = :e"), {"e": "office" + DOMAIN})
    except OperationalError:
        pytest.skip("Database not running")
    yield
    with get_engine().begin() as conn:
        clean(conn)
        conn.execute(text("DELETE FROM property_services WHERE property_id = 1 "
                          "AND service_code IN ('renovation', 'facilities_booking', 'fees')"))
        for code, on in saved:
            conn.execute(text("INSERT INTO property_services VALUES (1, :c, :e)"), {"c": code, "e": on})


def ask(message):
    with get_engine().begin() as conn:
        return reply_for(conn, TG, TG, message)


def test_fees_contact_and_switched_off_services(world):
    with get_engine().begin() as conn:
        unit = conn.execute(text("SELECT unit_id FROM residents WHERE telegram_user_id = :t"), {"t": TG}).scalar_one()
        conn.execute(text("UPDATE properties SET guardhouse_phone = '03-1111 2222' WHERE id = 1"))
        conn.execute(text("INSERT INTO fee_invoices (unit_id, period, amount_rm) VALUES (:u, :d, 123.45)"),
                     {"u": unit, "d": PERIOD})
        conn.execute(text("INSERT INTO property_services VALUES (1, 'fees', true), (1, 'renovation', false), "
                          "(1, 'facilities_booking', false) ON CONFLICT (property_id, service_code) "
                          "DO UPDATE SET enabled = EXCLUDED.enabled"))
    fees = ask("/fees")
    assert "Jan 2031: RM123.45" in fees and "Total: RM" in fees
    assert "03-1111 2222" in ask("/contact") and "999" in ask("/contact")
    assert "not offered" in ask("/book")
    assert "not offered" in ask("/renovate")
    with get_engine().begin() as conn:  # the other property's resident sees nothing of this unit
        assert "RM123.45" not in reply_for(conn, OTHER, OTHER, "/fees")
        conn.execute(text("UPDATE property_services SET enabled = false WHERE property_id = 1 AND service_code = 'fees'"))
    assert "not offered" in ask("/fees")


def test_announcement_is_sent_to_the_property_only(world, monkeypatch):
    sent = []

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))
    monkeypatch.setattr(announce_routes, "send_message", fake_send)
    monkeypatch.setattr(announce_routes, "PAUSE_SECONDS", 0)
    office = TestClient(app)
    assert office.post("/auth/login", json={"email": "office" + DOMAIN, "password": PASSWORD}).status_code == 200
    assert office.post("/announcements", json={"title": "x", "body": "too short title"}).status_code == 422
    made = office.post("/announcements", json={"title": TITLE, "body": "No water on Saturday 9 am - 1 pm."})
    assert made.status_code == 201
    chats = [chat for chat, _ in sent]
    assert TG in chats and OTHER not in chats
    assert all(message.startswith("📢 ") and TITLE in message for _, message in sent)
    listed = office.get("/announcements").json()
    mine = next(a for a in listed["items"] if a["title"] == TITLE)
    assert mine["sent_count"] == len(sent) and mine["failed_count"] == 0
    assert TITLE in ask("/announcements")
    with get_engine().begin() as conn:
        assert TITLE not in reply_for(conn, OTHER, OTHER, "/announcements")
