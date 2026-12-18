"""Day 11 (FR-56, FR-57): branch office holidays, the HQ notification centre and announcement categories/scheduling.
A JMB admin closes their office for a holiday without HQ approval; HQ is notified and residents get a Telegram notice;
the bot tells residents the office is closed (complaints still accepted); the HQ map turns the property blue unless it
has an emergency. Each login reads its own notifications; a JMB admin never sees another property's.
Uses the Docker database (skipped if down). Nothing reaches Telegram (conftest)."""

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import holidays, notifications
from app.db import get_engine
from app.main import app
from app.resident_info import contact_text
from app.routers import announcements
from app.routers.management import map_status
from app.security.passwords import hash_password

DOMAIN = "@test-hq-notices.fixflow.test"
PASSWORD = "Test-Password-2026"
MARK = "Pytest HQ "  # every holiday / announcement / notification title made here starts with this


def clean(conn):
    mine = "SELECT id FROM staff_users WHERE email LIKE :d"
    d = {"d": "%" + DOMAIN}
    conn.execute(text("DELETE FROM notifications WHERE title LIKE :m OR body LIKE :m OR title LIKE :t"),
                 {"m": "%" + MARK + "%", "t": "%" + MARK.strip() + "%"})
    conn.execute(text(f"DELETE FROM property_holidays WHERE created_by IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM announcements WHERE created_by IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM audit_log WHERE actor_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM notification_reads WHERE staff_id IN ({mine})"), d)
    conn.execute(text(f"DELETE FROM property_access WHERE staff_id IN ({mine})"), d)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), d)


@pytest.fixture
def accounts(monkeypatch):
    sent = []

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))

    monkeypatch.setattr(announcements, "send_message", fake_send)
    monkeypatch.setattr(announcements, "PAUSE_SECONDS", 0)
    try:
        with get_engine().begin() as conn:
            clean(conn)
            for role, prop in (("manager", None), ("admin", 1), ("staff", 1), ("admin6", 6)):
                staff_id = conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                                             "VALUES (:e, :p, :r, true) RETURNING id"),
                                        {"e": role + DOMAIN, "p": hash_password(PASSWORD),
                                         "r": role.rstrip("6")}).scalar_one()
                if prop:
                    conn.execute(text("INSERT INTO property_access (staff_id, property_id) VALUES (:s, :p)"),
                                 {"s": staff_id, "p": prop})
            conn.execute(text("UPDATE property_holidays SET cancelled_at = now() WHERE 1 = 0"))
    except OperationalError:
        pytest.skip("Database not running")
    yield sent
    with get_engine().begin() as conn:
        clean(conn)


def login(role):
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": role + DOMAIN, "password": PASSWORD}).status_code == 200
    return client


def far_future(days=0):
    """Dates no real holiday uses, so the test never clashes with the office's own."""
    return date(2099, 1, 5) + timedelta(days=days)


def test_admin_closes_the_office_hq_is_told_and_residents_get_a_notice(accounts):
    admin, manager = login("admin"), login("manager")
    before = manager.get("/notifications/count").json()["unread"]
    made = admin.post("/holidays", json={"title": MARK + "Christmas", "starts_on": str(far_future()),
                                         "ends_on": str(far_future()), "property_id": 6})
    assert made.status_code == 201, made.text
    assert made.json()["property"] == "Residensi"  # an admin's own property, whatever property_id says
    assert made.json()["reopens_on"] == str(far_future(1))  # the day after, by default
    after = manager.get("/notifications").json()
    assert after["unread"] == before + 2  # the closure notice + the announcement to residents
    notice = next(n for n in after["items"] if n["category"] == "holiday")
    assert notice["title"] == f"Residensi: office closed – {MARK}Christmas" and not notice["read"]
    assert "Submitted by Residensi JMB admin" in notice["body"]
    listing = admin.get("/announcements").json()
    sent = listing["items"][0]
    assert sent["category"] == "holiday" and sent["sent_at"] and "closed" in sent["body"]
    assert sent["sent_count"] == listing["residents_on_telegram"] == len(accounts)  # saved after the holiday commits
    assert all("Pejabat Pengurusan Residensi" in m for _, m in accounts)  # the Telegram notice, if anyone is linked
    assert admin.post("/holidays", json={"title": MARK + "Clash", "starts_on": str(far_future()),
                                         "ends_on": str(far_future(2))}).status_code == 409


def test_holiday_rules(accounts):
    admin, staff = login("admin"), login("staff")
    base = {"title": MARK + "Rule", "notify_residents": False}
    assert admin.post("/holidays", json={**base, "starts_on": str(far_future(3)), "ends_on": str(far_future(2))}).status_code == 422
    assert admin.post("/holidays", json={**base, "starts_on": "2020-01-01", "ends_on": "2020-01-02"}).status_code == 422
    assert admin.post("/holidays", json={**base, "starts_on": str(far_future()), "ends_on": str(far_future(40))}).status_code == 422
    assert admin.post("/holidays", json={**base, "starts_on": str(far_future()), "ends_on": str(far_future()),
                                         "reopens_on": str(far_future())}).status_code == 422
    assert staff.post("/holidays", json={**base, "starts_on": str(far_future()), "ends_on": str(far_future())}).status_code == 403
    assert staff.get("/holidays").status_code == 200  # staff can see them
    manager = login("manager")
    assert manager.post("/holidays", json={**base, "starts_on": str(far_future()), "ends_on": str(far_future())}).status_code == 422
    made = manager.post("/holidays", json={**base, "property_id": 6, "starts_on": str(far_future()), "ends_on": str(far_future())})
    assert made.status_code == 201 and made.json()["property"] == "Taman Seri Murni"
    listed = manager.get("/holidays").json()  # HQ overview: every property
    assert {p["name"] for p in listed["properties"]} >= {"Residensi", "Taman Seri Murni"}
    assert admin.post(f"/holidays/{made.json()['id']}/cancel").status_code == 404  # not their property
    assert manager.post(f"/holidays/{made.json()['id']}/cancel").json() == {"id": made.json()["id"], "cancelled": True}


def test_closed_office_changes_the_bot_reply_and_the_map(accounts):
    today = holidays.today()
    with get_engine().begin() as conn:
        manager_id = conn.execute(text("SELECT id FROM staff_users WHERE email = :e"), {"e": "manager" + DOMAIN}).scalar_one()
        # a property whose office is open today (a real holiday today must not change what is tested)
        pid = next(p for p in conn.execute(text("SELECT id FROM properties WHERE archived_at IS NULL ORDER BY id")).scalars()
                   if holidays.closed_on(conn, p) is None)
        conn.execute(text("INSERT INTO property_holidays (property_id, title, starts_on, ends_on, reopens_on, created_by) "
                          "VALUES (:p, :t, :s, :s, :r, :u)"),
                     {"p": pid, "t": MARK + "Today", "s": today, "r": today + timedelta(days=1), "u": manager_id})
        note = holidays.closed_note(conn, pid)
        assert f"({MARK}Today)" in note and "emergencies are still handled at once" in note
        resident = {"unit_id": conn.execute(text("SELECT id FROM units WHERE property_id = :p LIMIT 1"), {"p": pid}).scalar_one()}
        assert note in contact_text(conn, resident)  # /contact: the automatic holiday reply
    rows = {r["id"]: r for r in login("manager").get("/portfolio").json()["properties"]}
    assert rows[pid]["office_closed"] and rows[pid]["holiday_title"] == MARK + "Today"
    assert rows[pid]["status"] == ("emergency" if rows[pid]["emergency"] else "holiday")
    assert rows[pid]["reopens_on"] == str(today + timedelta(days=1))


def test_map_status_keeps_emergencies_red_while_closed():
    row = {"active": True, "emergency": 0, "overdue": 3, "maintenance_late": 0, "office_closed": True}
    assert map_status(row) == "holiday"
    assert map_status({**row, "emergency": 1}) == "emergency"
    assert map_status({**row, "office_closed": False}) == "attention"
    assert map_status({**row, "active": False}) == "inactive"


def test_reopening_tells_hq_once(accounts):
    with get_engine().begin() as conn:
        manager_id = conn.execute(text("SELECT id FROM staff_users WHERE email = :e"), {"e": "manager" + DOMAIN}).scalar_one()
        conn.execute(text("INSERT INTO property_holidays (property_id, title, starts_on, ends_on, reopens_on, created_by) "
                          "VALUES (7, :t, :s, :s, :r, :u)"),
                     {"t": MARK + "Over", "s": far_future(), "r": far_future(1), "u": manager_id})
    assert holidays.run_reopenings(far_future(1)) >= 1
    assert holidays.run_reopenings(far_future(1)) == 0  # once
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM notifications WHERE category = 'reopened' AND body LIKE :m"),
                            {"m": "%" + MARK + "Over%"}).scalar() == 1


def test_each_login_reads_its_own_and_admins_see_only_their_property(accounts):
    with get_engine().begin() as conn:
        one = notifications.add(conn, 1, "emergency", MARK + "lift stuck", "", "/complaints/1")
        six = notifications.add(conn, 6, "holiday", MARK + "closed", "")
    manager, admin, admin6 = login("manager"), login("admin"), login("admin6")
    seen_by_admin = {n["id"] for n in admin.get("/notifications", params={"page_size": 100}).json()["items"]}
    assert one in seen_by_admin and six not in seen_by_admin
    assert admin.post(f"/notifications/{six}/read").status_code == 404
    urgent = manager.get("/notifications", params={"urgent": True}).json()["items"]
    assert any(n["id"] == one for n in urgent) and all(n["urgent"] for n in urgent)
    assert manager.post(f"/notifications/{one}/read").json() == {"id": one, "read": True}
    mine = {n["id"]: n["read"] for n in manager.get("/notifications", params={"page_size": 100}).json()["items"]}
    assert mine[one] and not mine[six]
    assert not {n["id"]: n["read"] for n in admin.get("/notifications", params={"page_size": 100}).json()["items"]}[one]
    admin6.post("/notifications/read-all")
    assert admin6.get("/notifications/count").json()["unread"] == 0
    assert manager.get("/notifications", params={"property_id": 6, "category": "holiday"}).json()["items"][0]["id"] == six
    assert login("staff").get("/notifications/count").status_code == 200


def test_scheduled_announcement_waits_then_goes_once(accounts):
    admin = login("admin")
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    made = admin.post("/announcements", json={"title": MARK + "AGM", "body": "Annual General Meeting on Sunday.",
                                              "category": "meeting", "send_at": later.isoformat()}).json()
    assert made["scheduled"] and accounts == []
    item = next(a for a in admin.get("/announcements").json()["items"] if a["id"] == made["id"])
    assert item["sent_at"] is None and item["category"] == "meeting"
    with get_engine().begin() as conn:
        resident = {"unit_id": conn.execute(text("SELECT id FROM units WHERE property_id = 1 LIMIT 1")).scalar_one()}
        from app.resident_info import announcements_text
        assert MARK + "AGM" not in announcements_text(conn, resident)  # residents only see what was sent
        conn.execute(text("UPDATE announcements SET send_at = now() - interval '1 minute' WHERE id = :i"), {"i": made["id"]})
    assert asyncio.run(announcements.send_due()) >= 1
    assert asyncio.run(announcements.send_due()) == 0  # never twice
    assert all(m.startswith("🗓️ Residensi: " + MARK + "AGM") for _, m in accounts)
    second = admin.post("/announcements", json={"title": MARK + "Gone", "body": "Cancelled one.",
                                                "send_at": later.isoformat()}).json()
    assert admin.post(f"/announcements/{second['id']}/cancel").json()["cancelled"]
    assert admin.post(f"/announcements/{made['id']}/cancel").status_code == 409  # already sent
