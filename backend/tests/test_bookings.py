"""Improvement guide item 9 (FR-42): facility bookings through Telegram, decided by staff on the website.

Guide test: two residents request the same exclusive hall slot. Only one booking can be confirmed. After a
cancellation the slot is available again, unless it is blocked for maintenance.
Uses the Docker database (skipped if down). Telegram is faked. Test residents, logins and bookings are removed.
"""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bookings import MALAYSIA_TIME
from app.bot.handlers import reply_for
from app.db import get_engine
from app.main import app
from app.routers import bookings as bookings_router
from app.security.passwords import hash_password

AINA, BALA = 900000151, 900000152  # fake Telegram user ids
UNITS = {AINA: "A-15-03", BALA: "B-15-03"}
DOMAIN = "@test-bookings.fixflow.test"
PASSWORD = "Test-Password-2026"
DAY = (datetime.now(MALAYSIA_TIME) + timedelta(days=3)).date()
DAY_TEXT = f"{DAY:%d/%m/%Y}"


def clean(conn):
    ids = {"a": AINA, "b": BALA}
    mine = "SELECT id FROM residents WHERE telegram_user_id IN (:a, :b)"
    conn.execute(text(f"DELETE FROM bookings WHERE resident_id IN ({mine})"), ids)
    conn.execute(text("DELETE FROM facility_closures WHERE reason LIKE 'Booking test%'"))
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b)"), ids)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def world(monkeypatch):
    told = []

    async def fake_send(chat_id, message):
        told.append((chat_id, message))

    monkeypatch.setattr(bookings_router, "send_message", fake_send)
    try:
        with get_engine().begin() as conn:
            clean(conn)
            for resident, unit in UNITS.items():
                conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                                  "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": resident, "u": unit})
            conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                              "VALUES (:e, :p, 'staff', true)"), {"e": "staff" + DOMAIN, "p": hash_password(PASSWORD)})
            conn.execute(text("UPDATE facilities SET active = true, needs_approval = true, capacity = 1, "
                              "opens_at = '09:00', closes_at = '23:00', slot_minutes = 180 WHERE code = 'hall' AND property_id = 1"))
            conn.execute(text("UPDATE facilities SET active = true, needs_approval = false, capacity = 1, "
                              "opens_at = '07:00', closes_at = '22:00', slot_minutes = 60 WHERE code = 'badminton' AND property_id = 1"))
    except OperationalError:
        pytest.skip("Database not running")
    staff = TestClient(app)
    assert staff.post("/auth/login", json={"email": "staff" + DOMAIN, "password": PASSWORD}).status_code == 200
    yield {"staff": staff, "told": told}
    with get_engine().begin() as conn:
        clean(conn)


def say(resident, message):
    with get_engine().begin() as conn:
        return reply_for(conn, resident, resident, message)


def booking_id(reply):
    return int(reply.split("BK-")[1][:6])


def decide(world, booking, approve=True, note=None):
    return world["staff"].post(f"/bookings/{booking}/decision", json={"approve": approve, "note": note})


def test_guide_one_exclusive_hall_slot(world):
    first = booking_id(say(AINA, f"/book hall {DAY_TEXT} 18:00"))
    second = booking_id(say(BALA, f"/book hall {DAY_TEXT} 18:00"))  # both may ASK for the slot
    waiting = [b for b in world["staff"].get("/bookings", params={"status": "requested"}).json() if b["id"] in (first, second)]
    assert {b["unit_no"] for b in waiting} == {"A-15-03", "B-15-03"}
    assert decide(world, first).json()["status"] == "confirmed"
    clash = decide(world, second)
    assert clash.status_code == 409 and "full" in clash.json()["detail"]  # only one can be confirmed
    assert world["told"][0][0] == AINA and f"BK-{first:06d}" in world["told"][0][1]
    # Aina cancels: the slot is free again and Bala's request can now be confirmed.
    assert "cancelled" in say(AINA, f"/cancel BK-{first:06d}")
    assert decide(world, second).json()["status"] == "confirmed"
    assert f"BK-{second:06d}" in say(BALA, "/bookings") and "confirmed" in say(BALA, "/bookings")
    # Bala cancels too, but now the hall is closed for maintenance: the slot cannot be booked.
    say(BALA, f"/cancel BK-{second:06d}")
    start = datetime.combine(DAY, datetime.min.time(), MALAYSIA_TIME) + timedelta(hours=17)
    with get_engine().begin() as conn:
        hall = conn.execute(text("SELECT id FROM facilities WHERE code = 'hall' AND property_id = 1")).scalar_one()
    closure = world["staff"].post("/bookings/closures", json={
        "facility_id": hall, "starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=6)).isoformat(),
        "reason": "Booking test: floor polishing"})
    assert closure.status_code == 200 and closure.json()["clashing_bookings"] == []
    assert "closed: Booking test: floor polishing" in say(AINA, f"/book hall {DAY_TEXT} 18:00")


def test_bot_checks_hours_grid_and_double_booking(world):
    assert "Facilities" in say(AINA, "/book") and "hall" in say(AINA, "/book")
    assert "09:00–23:00" in say(AINA, f"/book hall {DAY_TEXT} 22:00")  # 22:00–01:00 is past closing time
    assert "slot 180" in say(AINA, f"/book hall {DAY_TEXT} 10:00")  # not on the 3-hour grid
    assert "not found" in say(AINA, f"/book spa {DAY_TEXT} 10:00").lower()
    past = (datetime.now(MALAYSIA_TIME) - timedelta(days=1)).date()
    assert "passed" in say(AINA, f"/book badminton {past:%d/%m/%Y} 10:00")
    assert "Format" in say(AINA, "/book hall tomorrow")
    # No approval needed: confirmed at once; the same resident cannot hold the slot twice; another is refused (full).
    reply = say(AINA, f"/book badminton {DAY_TEXT} 08:00")
    assert "confirmed" in reply
    assert "already have" in say(AINA, f"/book badminton {DAY_TEXT} 08:00")
    assert "full" in say(BALA, f"/book badminton {DAY_TEXT} 08:00")
    assert "not found" in say(BALA, f"/cancel BK-{booking_id(reply):06d}").lower()  # not Bala's booking


def test_staff_reject_with_a_reason_and_checks(world):
    request = booking_id(say(AINA, f"/book hall {DAY_TEXT} 12:00"))
    assert decide(world, request, approve=False).status_code == 422  # a rejection needs a reason
    answer = decide(world, request, approve=False, note="Hall booked for the AGM")
    assert answer.json()["status"] == "rejected" and "AGM" in world["told"][-1][1]
    assert decide(world, request).status_code == 409  # already decided
    facilities = world["staff"].get("/bookings/facilities").json()
    hall = next(f for f in facilities if f["code"] == "hall")
    bad = {**{k: hall[k] for k in ("opens_at", "slot_minutes", "capacity", "needs_approval", "active")}, "closes_at": "08:00"}
    assert world["staff"].post(f"/bookings/facilities/{hall['id']}", json=bad).status_code == 422
    assert TestClient(app).get("/bookings").status_code == 401
