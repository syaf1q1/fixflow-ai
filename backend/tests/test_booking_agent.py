"""FR-48: the AI booking assistant, booking fees and deposits, receipts, reminders and the monthly report.

The AI is replaced by a scripted fake (no OpenAI call): the tests check what the CODE does with the AI's tool calls.
- The assistant sees only the resident's own property; free times come from the booking rules; a booking it makes has
  the guests, fee (per slot) and deposit, and the reply card comes from the code.
- A full slot, too many guests or a made-up time are refused by the code and returned to the AI as an error.
- "Not about booking" hands the message back to the normal complaint flow; an AI failure gives the /book format.
- Receipt photo with caption BK-…; staff mark paid (deposit held), then refund or keep it (reason needed).
- One reminder the day before a confirmed booking; the monthly CSV lists the booking.
Uses the Docker database (skipped if down). Everything made here is removed afterwards; nothing is sent.
"""

import asyncio
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import bookings
from app.ai import booking_agent
from app.bot import handlers
from app.bot.handlers import attach_photo, find_resident
from app.db import get_engine
from app.main import app
from app.routers import bookings as booking_routes
from app.security.passwords import hash_password

DOMAIN = "@test-agent.fixflow.test"
PASSWORD = "Test-Password-2026"
AINA, BALA, OTHER = 900000211, 900000212, 900000213
CODE = "agenttest"
NOW = datetime.now(bookings.MALAYSIA_TIME).replace(second=0, microsecond=0)
DAY = (NOW + timedelta(days=3)).date()


def clean(conn):
    conn.execute(text("DELETE FROM complaint_events WHERE complaint_id IN (SELECT c.id FROM complaints c JOIN residents r "
                      "ON r.id = c.resident_id WHERE r.telegram_user_id IN (:a, :b, :o))"), {"a": AINA, "b": BALA, "o": OTHER})
    conn.execute(text("DELETE FROM complaints WHERE resident_id IN (SELECT id FROM residents WHERE telegram_user_id "
                      "IN (:a, :b, :o))"), {"a": AINA, "b": BALA, "o": OTHER})
    conn.execute(text("DELETE FROM bookings WHERE facility_id IN (SELECT id FROM facilities WHERE code = :c)"), {"c": CODE})
    conn.execute(text("DELETE FROM facilities WHERE code = :c"), {"c": CODE})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b, :o)"), {"a": AINA, "b": BALA, "o": OTHER})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def world():
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text(
                "INSERT INTO facilities (property_id, code, name, purpose, opens_at, closes_at, slot_minutes, capacity, "
                "needs_approval, fee_rm, deposit_rm, max_guests, max_slots, active) VALUES (1, :c, 'Agent Test BBQ', "
                "'Family gatherings', '10:00', '22:00', 240, 1, true, 50, 100, 30, 2, true)"), {"c": CODE})
            terrace = conn.execute(text("SELECT id FROM properties WHERE code = 'BUNGA-RAYA'")).scalar_one()
            for tg, prop in ((AINA, 1), (BALA, 1), (OTHER, terrace)):
                conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) SELECT id, :t, :t "
                                  "FROM units WHERE property_id = :p ORDER BY id LIMIT 1 OFFSET 40"), {"t": tg, "p": prop})
            conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) VALUES "
                              "(:e, :p, 'admin', true)"), {"e": "office" + DOMAIN, "p": hash_password(PASSWORD)})
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) SELECT id, 1 FROM staff_users "
                              "WHERE email = :e"), {"e": "office" + DOMAIN})
    except OperationalError:
        pytest.skip("Database not running")
    for tg in (AINA, BALA, OTHER):
        booking_agent.end_session(tg)
    yield
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM property_access WHERE staff_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                     {"d": "%" + DOMAIN})
        clean(conn)
    for tg in (AINA, BALA, OTHER):
        booking_agent.end_session(tg)


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"call-{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


def say(words):
    return {"role": "assistant", "content": words}


class Script:
    """A fake model: returns the scripted messages in order and keeps what it was shown."""

    def __init__(self, *steps):
        self.steps, self.seen = list(steps), []

    def __call__(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        return self.steps.pop(0), None


def resident(tg):
    with get_engine().connect() as conn:
        return find_resident(conn, tg)


def turn(tg, words, script, history=()):
    with get_engine().begin() as conn:
        return booking_agent.converse(conn, resident(tg), list(history), words, chat=script, now=NOW)


def test_assistant_finds_free_times_and_books_with_fee_and_deposit(world):
    day = DAY.isoformat()
    first = Script(call("list_facilities"), call("find_free_times", facility_code=CODE, date=day),
                   say("BBQ free at 10:00, 14:00 and 18:00. Book 18:00 for 15 people? Fee RM50, deposit RM100."))
    result = turn(AINA, "Boleh saya tempah BBQ untuk 15 orang?", first)
    tool_answers = [json.loads(m["content"]) for m in first.seen[-1] if m["role"] == "tool"]
    assert [f["code"] for f in tool_answers[0]["facilities"] if f["code"] == CODE] == [CODE]
    assert all(f["code"] != "court" for f in tool_answers[0]["facilities"])        # only Residensi's facilities
    assert [s["start"] for s in tool_answers[1]["free"]] == ["10:00", "14:00", "18:00"]
    assert not result["finished"] and "18:00" in result["reply"]
    assert all(m["role"] in ("user", "assistant") for m in result["history"])       # words only between turns

    second = Script(call("make_booking", facility_code=CODE, date=day, start_time="18:00", guests=15), say("Done!"))
    done = turn(AINA, "ya, 18:00", second, result["history"])
    assert done["finished"] and done["booking_id"]
    card = done["reply"]
    assert card.startswith("Request BK-") or "BK-" in card.split("\n")[0]
    assert "Guests — 15 people" in card and "Booking fee — RM50.00" in card and "Refundable deposit — RM100.00" in card
    assert "receipt" in card                                                          # how to pay
    with get_engine().connect() as conn:
        row = conn.execute(text("SELECT status, guests, fee_rm, deposit_rm, payment, source FROM bookings WHERE id = :b"),
                           {"b": done["booking_id"]}).one()
    assert (row.status, row.guests, float(row.fee_rm), float(row.deposit_rm), row.payment, row.source) == \
        ("requested", 15, 50.0, 100.0, "unpaid", "agent")


def test_code_refuses_what_the_rules_do_not_allow(world):
    day = DAY.isoformat()
    with get_engine().begin() as conn:  # 18:00 already confirmed for Bala
        booking_id, _ = bookings.request(conn, resident(BALA), CODE, DAY, 18, 0, NOW)
        conn.execute(text("UPDATE bookings SET status = 'confirmed' WHERE id = :b"), {"b": booking_id})
    script = Script(call("make_booking", facility_code=CODE, date=day, start_time="18:00"),
                    call("make_booking", facility_code=CODE, date=day, start_time="14:00", guests=80),
                    call("make_booking", facility_code=CODE, date=day, start_time="11:15"),
                    call("find_free_times", facility_code="court", date=day),
                    say("Sorry, that time is full."))
    result = turn(AINA, "BBQ 18:00 for 80 people", script)
    errors = [json.loads(m["content"]).get("error", "") for m in script.seen[-1] if m["role"] == "tool"]
    assert "full" in errors[0] and "at most 30" in errors[1] and "slot" in errors[2] and "No such facility" in errors[3]
    assert not result["finished"] and result["booking_id"] is None
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM bookings b JOIN residents r ON r.id = b.resident_id "
                                 "WHERE r.telegram_user_id = :t"), {"t": AINA}).scalar() == 0


def test_plain_booking_words_are_recognised():
    for words in ("Book bbq this saturday evening for 15 people", "nak tempah dewan Sabtu malam",
                  "Is the hall free on Friday?", "can I reserve the court tomorrow", "BBQ kosong tak Sabtu ni?"):
        assert bookings.looks_like_booking(words), words
    for words in ("The BBQ pit is broken", "Pool water is dirty since this morning", "Lif blok A rosak",
                  "Air paip bocor di dapur", "My facebook is hacked"):
        assert not bookings.looks_like_booking(words), words


def test_bot_hands_back_complaints_and_survives_an_ai_failure(world, monkeypatch):
    sent, complaints = [], []

    async def fake_send(chat_id, message):
        sent.append(message)

    async def fake_typing(chat_id):
        return None

    async def fake_ai(chat_id, complaint_id, complaint_text, *more):
        complaints.append(complaint_text)

    monkeypatch.setattr(handlers, "send_message", fake_send)
    monkeypatch.setattr(handlers, "send_typing", fake_typing)
    monkeypatch.setattr(handlers, "run_ai_and_reply", fake_ai)
    monkeypatch.setattr(handlers, "check_message", lambda telegram_user_id: "ok")  # many messages in one minute here

    def message(words):
        return {"message": {"chat": {"id": AINA, "type": "private"}, "from": {"id": AINA}, "text": words}}

    monkeypatch.setattr(booking_agent, "openai_chat", Script(say("Which day would you like the BBQ?")))
    asyncio.run(handlers.handle_update(message("/book BBQ please")))
    assert sent[-1] == "Which day would you like the BBQ?" and booking_agent.load_session(AINA)

    script = Script(call("not_about_booking"))
    monkeypatch.setattr(booking_agent, "openai_chat", script)
    asyncio.run(handlers.handle_update(message("Lif blok A rosak sejak pagi")))  # during the chat: a complaint
    assert complaints == ["Lif blok A rosak sejak pagi"] and booking_agent.load_session(AINA) is None

    # Plain words without /book (what residents really type) also reach the assistant ...
    monkeypatch.setattr(booking_agent, "openai_chat", Script(say("Saturday 19 Dec: 18:00 or 20:00?")))
    asyncio.run(handlers.handle_update(message("Book bbq this saturday evening for 15 people")))
    assert sent[-1] == "Saturday 19 Dec: 18:00 or 20:00?" and complaints == ["Lif blok A rosak sejak pagi"]
    booking_agent.end_session(AINA)
    # ... but an emergency never waits for it, and a broken BBQ pit is a complaint, not a booking
    asyncio.run(handlers.handle_update(message("Fire at the BBQ area, I want to book the fire brigade")))
    asyncio.run(handlers.handle_update(message("The BBQ pit is broken")))
    assert complaints[-2:] == ["Fire at the BBQ area, I want to book the fire brigade", "The BBQ pit is broken"]

    def broken(messages, tools):
        raise TimeoutError

    monkeypatch.setattr(booking_agent, "openai_chat", broken)
    asyncio.run(handlers.handle_update(message("/book gym tomorrow morning")))
    assert sent[-1] == handlers.MESSAGES["agent_down"]
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM complaint_events WHERE complaint_id IN (SELECT c.id FROM complaints c JOIN residents r "
                          "ON r.id = c.resident_id WHERE r.telegram_user_id = :t)"), {"t": AINA})
        conn.execute(text("DELETE FROM complaints WHERE resident_id IN (SELECT id FROM residents WHERE telegram_user_id = :t)"),
                     {"t": AINA})


def test_receipt_payment_deposit_reminder_and_report(world, monkeypatch):
    told = []

    async def fake_send(chat_id, message):
        told.append(message)

    monkeypatch.setattr(booking_routes, "send_message", fake_send)
    soon = NOW + timedelta(hours=20)
    soon = soon.replace(hour=14, minute=0) if soon.hour < 14 else soon.replace(hour=18, minute=0)
    with get_engine().begin() as conn:
        booking_id, _ = bookings.request(conn, resident(AINA), CODE, soon.date(), soon.hour, 0,
                                         NOW - timedelta(minutes=1), guests=10)
        conn.execute(text("UPDATE bookings SET status = 'confirmed' WHERE id = :b"), {"b": booking_id})
        ref = bookings.ref(booking_id)
        assert attach_photo(conn, resident(BALA), "x.jpg", ref)[1] is False                    # not Bala's booking
        reply, used = attach_photo(conn, resident(AINA), "receipt-test.jpg", ref.lower())
        assert used and reply == bookings.MESSAGES["receipt"].format(ref=ref)
    office = TestClient(app)
    assert office.post("/auth/login", json={"email": "office" + DOMAIN, "password": PASSWORD}).status_code == 200
    assert office.post(f"/bookings/{booking_id}/payment", json={"action": "refund_deposit"}).status_code == 409
    paid = office.post(f"/bookings/{booking_id}/payment", json={"action": "paid"}).json()
    assert paid["payment"] == "paid" and paid["deposit_status"] == "held"
    assert office.post(f"/bookings/{booking_id}/payment", json={"action": "keep_deposit"}).status_code == 422
    kept = office.post(f"/bookings/{booking_id}/payment", json={"action": "keep_deposit", "note": "Grill left dirty"})
    assert kept.json()["deposit_status"] == "kept" and "Grill left dirty" in told[-1]

    day_before = soon - timedelta(hours=12)
    reminders = bookings.due_reminders(day_before)
    assert [m for _, m in reminders if ref in m and "Reminder" in m]
    assert not [m for _, m in bookings.due_reminders(day_before) if ref in m]  # once only

    report = office.get("/bookings/report.csv", params={"month": f"{soon:%Y-%m}"})
    assert report.status_code == 200 and ref in report.text and "Agent Test BBQ" in report.text
    assert office.get("/bookings/report.csv", params={"month": "2026-13"}).status_code == 422
