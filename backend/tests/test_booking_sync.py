"""FR-52: confirmed bookings go to the management office's Google Calendar with the resident as a guest and are
emailed; cancelled ones leave the calendar; failures are saved for staff and tried again; without Composio only the
email goes. Composio and the mailer are FAKES here (no Google, no Gmail, nothing sent). Uses the Docker database
(skipped if down); everything made here is removed."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import booking_sync, bookings
from app.bot.handlers import find_resident
from app.db import get_engine
from app.main import app
from app.security.passwords import hash_password

REAL_SYNC = booking_sync.sync_booking  # conftest switches syncing off for every other test
REAL_AFTER_LINK = booking_sync.after_phone_linked
DOMAIN = "@test-sync.fixflow.test"
PASSWORD = "Test-Password-2026"
TG = 900000251
CODE = "synctest"
EMAIL = "resident" + DOMAIN


def clean(conn):
    conn.execute(text("DELETE FROM bookings WHERE facility_id IN (SELECT id FROM facilities WHERE code = :c)"), {"c": CODE})
    conn.execute(text("DELETE FROM facilities WHERE code = :c"), {"c": CODE})
    conn.execute(text("DELETE FROM resident_profiles WHERE email = :e"), {"e": EMAIL})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": TG})
    conn.execute(text("DELETE FROM property_access WHERE staff_id IN (SELECT id FROM staff_users WHERE email LIKE :d)"),
                 {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})


@pytest.fixture
def world(monkeypatch):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            conn.execute(text(
                "INSERT INTO facilities (property_id, code, name, opens_at, closes_at, slot_minutes, capacity, "
                "needs_approval, fee_rm, deposit_rm, active) VALUES (1, :c, 'Sync Test Court', '08:00', '22:00', 60, 1, "
                "false, 0, 0, true)"), {"c": CODE})
            resident_id = conn.execute(text(
                "INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) SELECT id, :t, :t FROM units "
                "WHERE property_id = 1 ORDER BY id LIMIT 1 OFFSET 44 RETURNING id"), {"t": TG}).scalar_one()
            conn.execute(text(
                "INSERT INTO resident_profiles (unit_id, full_name, email, phone, occupant, email_verified_at, resident_id) "
                "SELECT unit_id, 'Sync Test', :e, '60120000251', 'owner', now(), id FROM residents WHERE id = :r"),
                {"e": EMAIL, "r": resident_id})
            conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) VALUES "
                              "(:e, :p, 'admin', true)"), {"e": "office" + DOMAIN, "p": hash_password(PASSWORD)})
            conn.execute(text("INSERT INTO property_access (staff_id, property_id) SELECT id, 1 FROM staff_users "
                              "WHERE email = :e"), {"e": "office" + DOMAIN})
    except OperationalError:
        pytest.skip("Database not running")
    calls, mails = [], []

    def fake_execute(slug, arguments, version):
        calls.append((slug, arguments))
        if slug == "GOOGLECALENDAR_CREATE_EVENT":
            return {"response_data": {"id": f"evt{len(calls)}", "htmlLink": "https://calendar.google.com/x"}}
        return {}

    monkeypatch.setattr(booking_sync, "execute", fake_execute)
    monkeypatch.setattr(booking_sync, "sync_booking", REAL_SYNC)
    monkeypatch.setattr(booking_sync, "can_deliver", lambda address: True)
    monkeypatch.setattr(booking_sync, "send_email", lambda to, subject, plain, html=None: mails.append((to, subject)))
    monkeypatch.setenv("COMPOSIO_API_KEY", "fake-key-for-tests")
    monkeypatch.setenv("COMPOSIO_USER_ID", "fixflow-test-office")
    yield calls, mails
    with get_engine().begin() as conn:
        clean(conn)


def book(hour):
    day = (datetime.now(bookings.MALAYSIA_TIME) + timedelta(days=3)).date()
    with get_engine().begin() as conn:
        booking_id, status = bookings.request(conn, find_resident(conn, TG), CODE, day, hour, 0)
    assert status == "confirmed"
    return booking_id


def state(booking_id):
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT calendar_status, calendar_event_id, emailed_at, sync_error, sync_attempts "
                                 "FROM bookings WHERE id = :b"), {"b": booking_id}).first()


def test_confirmed_booking_goes_to_calendar_and_email_then_leaves_when_cancelled(world):
    calls, _ = world
    booking_id = book(10)
    REAL_SYNC(booking_id)
    (slug, event), (mail_slug, mail) = calls
    assert slug == "GOOGLECALENDAR_CREATE_EVENT" and event["attendees"] == [EMAIL]  # on the resident's own calendar
    assert event["timezone"] == "Asia/Kuala_Lumpur" and event["start_datetime"].endswith("T10:00:00")
    assert event["summary"].startswith(bookings.ref(booking_id)) and event["send_updates"] == "all"
    assert mail_slug == "GMAIL_SEND_EMAIL" and mail["recipient_email"] == EMAIL and bookings.ref(booking_id) in mail["subject"]
    row = state(booking_id)
    assert (row.calendar_status, row.calendar_event_id, row.sync_error) == ("added", "evt1", None) and row.emailed_at

    REAL_SYNC(booking_id)  # nothing new: never a second event or email
    assert len(calls) == 2
    with get_engine().begin() as conn:
        bookings.cancel(conn, find_resident(conn, TG), f"/cancel {bookings.ref(booking_id)}")
        assert booking_id in conn.execute(text(booking_sync._FOR_RESIDENT),
                                          {"r": find_resident(conn, TG)["id"]}).scalars().all()
    REAL_SYNC(booking_id)
    assert calls[-1] == ("GOOGLECALENDAR_DELETE_EVENT", {"event_id": "evt1", "send_updates": "all",
                                                         "calendar_id": "primary"})
    assert state(booking_id).calendar_status == "removed"


def test_a_failure_is_saved_and_tried_again_without_doubling(world, monkeypatch):
    calls, _ = world
    booking_id = book(12)

    def down(slug, arguments, version):
        raise booking_sync.SyncError("Google Calendar is not connected")

    monkeypatch.setattr(booking_sync, "execute", down)
    assert REAL_SYNC(booking_id)["error"] == "Google Calendar is not connected"
    row = state(booking_id)
    assert row.calendar_status == "failed" and row.sync_error and row.sync_attempts == 1 and row.emailed_at is None
    with get_engine().connect() as conn:  # the backend's regular check will pick it up
        assert booking_id in conn.execute(text(booking_sync._RETRY), {"most": booking_sync.MAX_ATTEMPTS}).scalars().all()

    monkeypatch.setattr(booking_sync, "execute", lambda slug, arguments, version: calls.append(slug) or (
        {"id": "evt-retry"} if slug == "GOOGLECALENDAR_CREATE_EVENT" else {}))
    REAL_SYNC(booking_id)
    row = state(booking_id)
    assert (row.calendar_status, row.calendar_event_id, row.sync_error) == ("added", "evt-retry", None) and row.emailed_at
    assert calls.count("GOOGLECALENDAR_CREATE_EVENT") == 1


def test_without_composio_the_resident_is_still_emailed(world, monkeypatch):
    calls, mails = world
    monkeypatch.delenv("COMPOSIO_API_KEY")
    booking_id = book(14)
    REAL_SYNC(booking_id)
    assert not calls and mails == [(EMAIL, f"Booking confirmed: {bookings.ref(booking_id)} Sync Test Court")]
    assert state(booking_id).calendar_status == "off"


def test_staff_see_the_calendar_state_and_can_add_it_again(world):
    calls, _ = world
    booking_id = book(16)
    office = TestClient(app)
    assert office.post("/auth/login", json={"email": "office" + DOMAIN, "password": PASSWORD}).status_code == 200
    assert office.get("/bookings/calendar").json() == {"composio": True}
    done = office.post(f"/bookings/{booking_id}/calendar").json()
    assert done["calendar"] == "added" and done["emailed"] is True
    listed = next(b for b in office.get("/bookings").json() if b["id"] == booking_id)
    assert listed["calendar_status"] == "added" and listed["emailed_at"] and listed["sync_error"] is None


def test_event_id_is_found_wherever_composio_puts_it():
    assert booking_sync.find_event_id({"id": "a"}) == "a"
    assert booking_sync.find_event_id({"response_data": {"id": "b"}}) == "b"
    assert booking_sync.find_event_id({"data": {"event": {"id": "c"}}}) == "c"
    assert booking_sync.find_event_id({"nothing": 1}) is None


def test_a_booking_made_before_the_phone_was_linked_gets_the_invite_after(world, monkeypatch):
    """FR-47/52: booked while HuniOne did not know the email -> office-only event; once linked -> new event with the
    resident as guest, the old one removed, and the email sent."""
    calls, _ = world
    booking_id = book(18)
    with get_engine().begin() as conn:  # made before the link: event without a guest, no email
        conn.execute(text("UPDATE bookings SET calendar_status = 'added', calendar_event_id = 'office-only' "
                          "WHERE id = :b"), {"b": booking_id})
        resident_id = find_resident(conn, TG)["id"]
    monkeypatch.setattr(booking_sync, "sync_booking", REAL_SYNC)
    assert REAL_AFTER_LINK(resident_id) == 1
    slugs = [slug for slug, _ in calls]
    assert slugs == ["GOOGLECALENDAR_DELETE_EVENT", "GOOGLECALENDAR_CREATE_EVENT", "GMAIL_SEND_EMAIL"]
    assert calls[0][1]["event_id"] == "office-only" and calls[1][1]["attendees"] == [EMAIL]
    row = state(booking_id)
    assert row.calendar_status == "added" and row.calendar_event_id != "office-only" and row.emailed_at
    assert REAL_AFTER_LINK(resident_id) == 0  # done once: never a second invite
