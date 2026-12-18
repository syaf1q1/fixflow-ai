"""Day 4 step 1: the staff ticket API (list, summary, ticket page, photo, message, close).

Real API, login and database; Telegram is a fake. Test tickets belong to a fake resident and are removed afterwards.
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app import photos
from app.bot.handlers import MESSAGES, ticket_no
from app.db import get_engine
from app.main import app
from app.routers import complaints as complaints_router
from app.security.passwords import hash_password

RESIDENT = 900000091
UNIT = "B-12-01"
DOMAIN = "@test-tickets.fixflow.test"
PASSWORD = "Test-Password-2026"


def clean(conn):
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"
    conn.execute(text(f"DELETE FROM complaint_events WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM jobs WHERE complaint_id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM audit_log WHERE target IN (SELECT 'complaint:' || id FROM ({mine}) x)"),
                 {"t": RESIDENT})
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id = :t"), {"t": RESIDENT})
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = 'Test Co (ticket tests)'"))


@pytest.fixture
def api(monkeypatch, tmp_path):
    try:
        with get_engine().begin() as conn:
            clean(conn)
            resident = conn.execute(text(
                "INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                "SELECT id, :t, :t FROM units WHERE unit_no = :u RETURNING id"), {"t": RESIDENT, "u": UNIT}).scalar_one()
            company = conn.execute(text(
                "INSERT INTO contractor_companies (name, trade) VALUES ('Test Co (ticket tests)', 'general') "
                "RETURNING id")).scalar_one()
            for name, role, company_id in (("staff", "staff", None), ("contractor", "contractor", company)):
                conn.execute(text("INSERT INTO staff_users (email, password_hash, role, company_id, email_verified) "
                                  "VALUES (:e, :p, :r, :c, true)"),
                             {"e": name + DOMAIN, "p": hash_password(PASSWORD), "r": role, "c": company_id})
    except OperationalError:
        pytest.skip("Database not running")
    sent = []

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))

    monkeypatch.setattr(complaints_router, "send_message", fake_send)
    monkeypatch.setattr(photos, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(complaints_router, "UPLOAD_DIR", tmp_path)
    client = TestClient(app)
    assert client.post("/auth/login", json={"email": "staff" + DOMAIN, "password": PASSWORD}).status_code == 200

    def add(text_in, urgency="normal", status="open", route="staff", hours_ago=0.0, photo=None):
        created = datetime.now(UTC) - timedelta(hours=hours_ago)
        with get_engine().begin() as conn:
            return conn.execute(text(
                "INSERT INTO complaints (resident_id, text, urgency, status, route, complaint_type, created_at, "
                "photo_path) VALUES (:r, :t, :u, :s, :route, 'electrical', :c, :p) RETURNING id"),
                {"r": resident, "t": text_in, "u": urgency, "s": status, "route": route, "c": created,
                 "p": photo}).scalar_one()

    yield client, add, sent, tmp_path
    with get_engine().begin() as conn:
        clean(conn)


def mine(rows, ids):
    return [r["id"] for r in rows if r["id"] in ids]


def test_queue_order_emergency_then_overdue_then_due_time(api):
    client, add, _, _ = api
    normal = add("Corridor light", "normal", hours_ago=1)
    overdue = add("Lift slow", "high", hours_ago=30)          # due after 24 h -> overdue
    emergency = add("Smoke in the bin room", "emergency")
    low = add("Paint peeling", "low", hours_ago=2)
    rows = client.get("/complaints").json()
    assert mine(rows, {normal, overdue, emergency, low}) == [emergency, overdue, normal, low]
    row = next(r for r in rows if r["id"] == overdue)
    assert row["overdue"] is True and row["ticket"] == ticket_no(overdue) and row["unit"] == UNIT
    assert "telegram_" not in str(rows).lower()  # no Telegram ids reach the website


def test_tabs_and_filters(api):
    client, add, _, _ = api
    staff = add("Corridor light")
    waiting = add("Special permission", "low", "waiting_approval", "approval")
    auto = add("Pool hours?", "low", "auto_replied", "auto_reply")
    closed = add("Old ticket", status="closed")
    ids = {staff, waiting, auto, closed}
    assert set(mine(client.get("/complaints").json(), ids)) == {staff, waiting}
    assert mine(client.get("/complaints?tab=approval").json(), ids) == [waiting]
    assert mine(client.get("/complaints?tab=staff").json(), ids) == [staff]
    assert mine(client.get("/complaints?tab=auto_replied").json(), ids) == [auto]
    assert mine(client.get("/complaints?tab=closed").json(), ids) == [closed]
    assert mine(client.get("/complaints?urgency=low&block=B").json(), ids) == [waiting]
    assert mine(client.get("/complaints?block=A").json(), ids) == []



def test_closed_list_is_newest_closed_first_for_the_board_column(api):
    client, add, _, _ = api
    old_report = add("Closed today", status="closed", hours_ago=200)
    new_report = add("Closed last week", status="closed", hours_ago=1)
    open_one = add("Still open")
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET closed_at = now() - interval '1 minute' WHERE id = :c"),
                     {"c": old_report})
        conn.execute(text("UPDATE complaints SET closed_at = now() - interval '7 days' WHERE id = :c"),
                     {"c": new_report})
    ids = {old_report, new_report, open_one}
    rows = client.get("/complaints?tab=closed").json()
    assert mine(rows, ids) == [old_report, new_report]  # by closing time, not by report time
    assert next(r for r in rows if r["id"] == old_report)["closed_at"] is not None
    assert len(client.get("/complaints?tab=closed&limit=1").json()) == 1
    assert client.get("/complaints?tab=closed&limit=0").status_code == 422
    assert client.get("/complaints?tab=closed&limit=201").status_code == 422
    assert next(r for r in client.get("/complaints").json() if r["id"] == open_one)["closed_at"] is None

def test_search_by_ticket_number_or_words(api):
    client, add, _, _ = api
    light = add("Lampu koridor 100% rosak")
    other = add("Paip bocor")
    assert mine(client.get("/complaints", params={"q": ticket_no(light)}).json(), {light, other}) == [light]
    assert mine(client.get("/complaints", params={"q": str(light)}).json(), {light, other}) == [light]
    assert mine(client.get("/complaints", params={"q": "100%"}).json(), {light, other}) == [light]
    assert mine(client.get("/complaints", params={"q": "%"}).json(), {light, other}) == [light]  # % is plain text


def test_filters_only_accept_known_values(api):
    client, _, _, _ = api
    assert client.get("/complaints?status=open';DROP TABLE complaints;--").status_code == 422
    assert client.get("/complaints?tab=everything").status_code == 422
    assert client.get("/complaints?block=AB").status_code == 422  # one letter (any: landed estates use streets)


def test_summary_counts(api):
    client, add, _, _ = api
    before = client.get("/complaints/summary").json()
    add("Smoke", "emergency")
    add("Permission", "low", "waiting_approval", "approval")
    add("Lift slow", "high", hours_ago=30)
    add("Pool?", "low", "auto_replied", "auto_reply")
    after = client.get("/complaints/summary").json()
    assert {k: after[k] - before[k] for k in after} == {
        "open": 3, "emergency": 1, "waiting_approval": 1, "overdue": 1, "auto_replied_today": 1,
        "fixed_30d": 0, "answered_30d": 0}


def test_ticket_page_shows_everything_and_is_audited(api):
    client, add, _, _ = api
    complaint_id = add("Corridor light broken")
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET route_reasons = '{auto_reply_blocked:not_a_policy_case}', "
                          "ai_reason = 'Common area light', location = 'common_area' WHERE id = :c"), {"c": complaint_id})
        conn.execute(text("INSERT INTO complaint_events (complaint_id, actor_type, event) VALUES (:c, 'ai', 'sorted')"),
                     {"c": complaint_id})
    page = client.get(f"/complaints/{complaint_id}").json()
    assert page["ticket"] == ticket_no(complaint_id) and page["text"] == "Corridor light broken"
    assert page["route_reasons"] == ["auto_reply_blocked:not_a_policy_case"]
    assert page["ai"]["reason"] == "Common area light" and page["timeline"][0]["by"] == "AI"
    assert "telegram_" not in str(page).lower()
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE action = 'view_complaint' AND target = :t"),
                            {"t": f"complaint:{complaint_id}"}).scalar_one() == 1
    assert client.get("/complaints/999999999").status_code == 404


def test_photo_only_for_staff(api):
    client, add, _, folder = api
    (folder / "abc123.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 10)
    with_photo = add("Broken tile", photo="abc123.jpg")
    no_photo = add("No photo")
    response = client.get(f"/complaints/{with_photo}/photo")
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    assert client.get(f"/complaints/{no_photo}/photo").status_code == 404
    assert TestClient(app).get(f"/complaints/{with_photo}/photo").status_code == 401


def test_staff_message_and_close(api):
    client, add, sent, _ = api
    complaint_id = add("Is BBQ allowed on the balcony?")
    reply = "BBQ is not in the house rules; please avoid open fire on balconies."
    assert client.post(f"/complaints/{complaint_id}/message", json={"text": reply}).json()["sent_to_resident"]
    assert sent[-1] == (RESIDENT, MESSAGES["decision"].format(ticket=ticket_no(complaint_id), reply=reply))
    response = client.post(f"/complaints/{complaint_id}/close", json={"note": "Thank you."})
    assert response.status_code == 200 and response.json()["status"] == "closed"
    assert sent[-1][1] == MESSAGES["closed"].format(ticket=ticket_no(complaint_id)) + "\n\nThank you." + "\n\n" + MESSAGES["ask_feedback"]
    assert client.post(f"/complaints/{complaint_id}/close").status_code == 409  # already closed (no body is fine)
    assert client.post(f"/complaints/{complaint_id}/message", json={"text": "hi"}).status_code == 409
    events = client.get(f"/complaints/{complaint_id}").json()["timeline"]
    assert [e["event"] for e in events] == ["staff_reply", "closed"]
    assert events[0]["by"] == "staff" + DOMAIN


def test_close_without_a_body_or_note(api):
    client, add, sent, _ = api
    complaint_id = add("Corridor light")
    assert client.post(f"/complaints/{complaint_id}/close").status_code == 200
    assert sent[-1][1] == MESSAGES["closed"].format(ticket=ticket_no(complaint_id)) + "\n\n" + MESSAGES["ask_feedback"]


def test_waiting_approval_cannot_be_closed_or_messaged(api):
    client, add, _, _ = api
    complaint_id = add("Permission", "low", "waiting_approval", "approval")
    assert client.post(f"/complaints/{complaint_id}/close", json={}).status_code == 409
    assert client.post(f"/complaints/{complaint_id}/message", json={"text": "hi"}).status_code == 409


def test_contractor_cannot_use_the_ticket_api(api):
    _, add, _, _ = api
    complaint_id = add("Corridor light")
    contractor = TestClient(app)
    contractor.post("/auth/login", json={"email": "contractor" + DOMAIN, "password": PASSWORD})
    for response in (contractor.get("/complaints"), contractor.get(f"/complaints/{complaint_id}"),
                     contractor.post(f"/complaints/{complaint_id}/close", json={})):
        assert response.status_code == 403
