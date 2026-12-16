"""FR-33: after staff close a ticket the resident answers "is it fixed?"; "not fixed" reopens the ticket.

Uses the Docker database (skipped if it is down). Fake residents, a test staff login and a test company are
removed afterwards. Telegram is a fake that collects the messages.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.bot.handlers import MESSAGES, reply_for, ticket_no
from app.db import get_engine
from app.feedback import MAX_REOPENS, parse_feedback
from app.main import app
from app.routers import complaints as complaints_router
from app.security.passwords import hash_password

ALI, BEN, CHONG = 900000071, 900000072, 900000073  # fake Telegram user ids
UNITS = {ALI: "A-17-01", BEN: "A-17-02", CHONG: "A-17-03"}
DOMAIN = "@test-feedback.fixflow.test"
PASSWORD = "Test-Password-2026"
COMPANY = "Feedback Test Elektrik Sdn Bhd"


def clean(conn):
    ids = {"a": ALI, "b": BEN, "c": CHONG}
    mine = "SELECT c.id FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id IN (:a, :b, :c)"
    for table in ("complaint_events", "jobs", "ai_runs"):
        conn.execute(text(f"DELETE FROM {table} WHERE complaint_id IN ({mine})"), ids)
    conn.execute(text(f"DELETE FROM audit_log WHERE target IN (SELECT 'complaint:' || id FROM ({mine}) x)"), ids)
    conn.execute(text(f"UPDATE complaints SET same_as = NULL WHERE id IN ({mine})"), ids)
    conn.execute(text(f"DELETE FROM complaints WHERE id IN ({mine})"), ids)
    conn.execute(text("DELETE FROM residents WHERE telegram_user_id IN (:a, :b, :c)"), ids)
    conn.execute(text("DELETE FROM staff_users WHERE email LIKE :d"), {"d": "%" + DOMAIN})
    conn.execute(text("DELETE FROM contractor_companies WHERE name = :n"), {"n": COMPANY})


@pytest.fixture
def world(monkeypatch):
    sent: list[tuple[int, str]] = []

    async def fake_send(chat_id, message):
        sent.append((chat_id, message))

    monkeypatch.setattr(complaints_router, "send_message", fake_send)
    monkeypatch.setattr(complaints_router, "process_complaint", lambda *args: None)  # no real AI
    try:
        with get_engine().begin() as conn:
            clean(conn)
            for telegram_id, unit_no in UNITS.items():
                conn.execute(text("INSERT INTO residents (unit_id, telegram_user_id, telegram_chat_id) "
                                  "SELECT id, :t, :t FROM units WHERE unit_no = :u"), {"t": telegram_id, "u": unit_no})
            conn.execute(text("INSERT INTO staff_users (email, password_hash, role, email_verified) "
                              "VALUES (:e, :p, 'staff', true)"), {"e": "staff" + DOMAIN, "p": hash_password(PASSWORD)})
            company = conn.execute(text("INSERT INTO contractor_companies (name, trade) VALUES (:n, 'electrical') "
                                        "RETURNING id"), {"n": COMPANY}).scalar_one()
    except OperationalError:
        pytest.skip("Database not running")
    staff = TestClient(app)
    assert staff.post("/auth/login", json={"email": "staff" + DOMAIN, "password": PASSWORD}).status_code == 200
    yield {"staff": staff, "sent": sent, "company": company}
    with get_engine().begin() as conn:
        clean(conn)


def say(telegram_id, message):
    with get_engine().begin() as conn:
        return reply_for(conn, telegram_id, telegram_id, message)


def ticket_of(telegram_id, words="Lampu koridor tingkat 17 Blok A rosak", status="open"):
    """A sorted common-area ticket from this resident (the AI is skipped)."""
    say(telegram_id, words)
    with get_engine().begin() as conn:
        complaint_id = conn.execute(text(
            "SELECT max(c.id) FROM complaints c JOIN residents r ON r.id = c.resident_id WHERE r.telegram_user_id = :t"),
            {"t": telegram_id}).scalar_one()
        conn.execute(text("UPDATE complaints SET status = :s, route = 'staff', complaint_type = 'electrical', "
                          "urgency = 'normal', location = 'common_area' WHERE id = :c"), {"s": status, "c": complaint_id})
    return complaint_id


def row(complaint_id):
    with get_engine().connect() as conn:
        return conn.execute(text("SELECT * FROM complaints WHERE id = :c"), {"c": complaint_id}).mappings().one()


def events(complaint_id):
    with get_engine().connect() as conn:
        return [tuple(e) for e in conn.execute(text(
            "SELECT event, actor_type, detail FROM complaint_events WHERE complaint_id = :c ORDER BY id"),
            {"c": complaint_id})]


def close(world, complaint_id):
    assert world["staff"].post(f"/complaints/{complaint_id}/close").status_code == 200


# ---------- reading the answer ----------

def test_parse_feedback():
    for yes in ("1", " ya ", "Yes!", "sudah", "Selesai.", "ok"):
        assert parse_feedback(yes) == (True, None), yes
    for no in ("2", "tidak", "No", "belum", "Belum selesai"):
        assert parse_feedback(no) == (False, None), no
    assert parse_feedback("2 air masih bocor") == (False, "air masih bocor")
    assert parse_feedback("2. Lampu masih mati") == (False, "Lampu masih mati")
    assert parse_feedback("2 " + "x" * 900)[1] == "x" * 500  # the reason is cut to 500 characters
    for other in ("Tidak ada air di unit saya", "1 lagi lampu rosak di tingkat 3", "12", "21 lampu rosak",
                  "Lif rosak", "/status", ""):
        assert parse_feedback(other) is None, other


# ---------- asking ----------

def test_closing_asks_the_resident_if_it_is_fixed(world):
    complaint_id = ticket_of(ALI)
    close(world, complaint_id)
    (chat, message), = world["sent"]
    assert chat == ALI and ticket_no(complaint_id) in message and MESSAGES["ask_feedback"] in message
    assert row(complaint_id)["feedback_asked_at"] is not None


def test_a_staff_logged_ticket_has_nobody_to_ask(world):
    complaint_id = world["staff"].post("/complaints", json={"source": "phone", "text": "Lampu lobi rosak"}).json()["id"]
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET status = 'open' WHERE id = :c"), {"c": complaint_id})
    close(world, complaint_id)
    assert row(complaint_id)["feedback_asked_at"] is None and world["sent"] == []
    with get_engine().begin() as conn:  # not a resident's ticket: remove it here
        conn.execute(text("DELETE FROM complaint_events WHERE complaint_id = :c"), {"c": complaint_id})
        conn.execute(text("DELETE FROM audit_log WHERE target = :t"), {"t": f"complaint:{complaint_id}"})
        conn.execute(text("DELETE FROM complaints WHERE id = :c"), {"c": complaint_id})


# ---------- answers ----------

def test_fixed_is_saved_and_thanked(world):
    complaint_id = ticket_of(ALI)
    close(world, complaint_id)
    before = world["staff"].get("/complaints/summary").json()
    assert say(ALI, "1") == MESSAGES["feedback_fixed"].format(ticket=ticket_no(complaint_id))
    saved = row(complaint_id)
    assert saved["feedback"] == "fixed" and saved["status"] == "closed" and saved["reopened_count"] == 0
    assert ("feedback_fixed", "resident", None) in events(complaint_id)
    after = world["staff"].get("/complaints/summary").json()
    assert after["fixed_30d"] == before["fixed_30d"] + 1 and after["answered_30d"] == before["answered_30d"] + 1
    closed = world["staff"].get("/complaints", params={"tab": "closed", "q": ticket_no(complaint_id)}).json()
    assert closed[0]["feedback"] == "fixed"
    assert say(ALI, "1") != MESSAGES["feedback_fixed"].format(ticket=ticket_no(complaint_id))  # only once


def test_not_fixed_reopens_the_ticket_for_staff(world):
    complaint_id = ticket_of(ALI)
    assert world["staff"].post(f"/complaints/{complaint_id}/assign", json={"company_id": world["company"]}).status_code == 200
    close(world, complaint_id)  # closed before the work was done
    assert say(ALI, "2 lampu masih mati") == MESSAGES["feedback_reopened"].format(ticket=ticket_no(complaint_id))
    saved = row(complaint_id)
    assert saved["status"] == "open" and saved["route"] == "staff" and saved["closed_at"] is None
    assert saved["reopened_count"] == 1 and saved["feedback"] == "not_fixed" and saved["sla_due_at"] is not None
    assert "Resident said not fixed: reopened" in saved["route_reasons"]
    assert events(complaint_id)[-2:] == [("feedback_not_fixed", "resident", "lampu masih mati"), ("reopened", "resident", None)]
    board = world["staff"].get("/complaints").json()
    assert next(r for r in board if r["id"] == complaint_id)["reopened"] == 1
    page = world["staff"].get(f"/complaints/{complaint_id}").json()
    assert page["reopened"] == 1 and page["feedback"] == "not_fixed"
    with get_engine().connect() as conn:  # the first job was cancelled when staff closed the ticket too early
        assert conn.execute(text("SELECT status FROM jobs WHERE complaint_id = :c"), {"c": complaint_id}).scalar_one() == "cancelled"
    # staff can send a contractor again
    assert world["staff"].post(f"/complaints/{complaint_id}/assign", json={"company_id": world["company"]}).status_code == 200


def test_every_close_asks_again_and_reopening_has_a_limit(world):
    complaint_id = ticket_of(ALI)
    for time in range(1, MAX_REOPENS + 1):
        close(world, complaint_id)
        assert row(complaint_id)["feedback"] is None  # a new question after every close
        assert say(ALI, "2") == MESSAGES["feedback_reopened"].format(ticket=ticket_no(complaint_id))
        assert row(complaint_id)["reopened_count"] == time
    close(world, complaint_id)
    assert say(ALI, "belum") == MESSAGES["feedback_limit"].format(ticket=ticket_no(complaint_id))
    saved = row(complaint_id)
    assert saved["status"] == "closed" and saved["feedback"] == "not_fixed" and saved["reopened_count"] == MAX_REOPENS


def test_a_number_without_a_waiting_ticket_is_a_normal_message(world):
    open_one = ticket_of(ALI)
    reply = say(ALI, "1")
    assert not reply.startswith("Terima kasih! Maklum balas")
    assert row(open_one)["feedback"] is None


def test_an_answer_counts_for_seven_days_only(world):
    complaint_id = ticket_of(ALI)
    close(world, complaint_id)
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE complaints SET feedback_asked_at = now() - interval '8 days' WHERE id = :c"),
                     {"c": complaint_id})
    say(ALI, "2")
    assert row(complaint_id)["status"] == "closed" and row(complaint_id)["feedback"] is None


def test_a_sentence_is_a_new_complaint_not_an_answer(world):
    complaint_id = ticket_of(ALI)
    close(world, complaint_id)
    say(ALI, "Tidak ada air di unit saya sejak pagi")
    assert row(complaint_id)["feedback"] is None and row(complaint_id)["status"] == "closed"


def test_nobody_can_answer_for_another_residents_ticket(world):
    complaint_id = ticket_of(ALI)
    close(world, complaint_id)
    say(CHONG, "2")
    assert row(complaint_id)["status"] == "closed" and row(complaint_id)["feedback"] is None


def test_a_joined_resident_who_says_not_fixed_reopens_the_main_ticket(world):
    main = ticket_of(ALI)
    joined = ticket_of(BEN, "Lampu koridor tingkat 17 gelap")
    with get_engine().begin() as conn:  # FR-30: Ben's report was joined to Ali's ticket
        conn.execute(text("UPDATE complaints SET status = 'linked', same_as = :m WHERE id = :j"), {"m": main, "j": joined})
    close(world, main)
    assert {chat for chat, _ in world["sent"]} == {ALI, BEN}  # both are asked
    assert say(BEN, "2") == MESSAGES["feedback_reopened"].format(ticket=ticket_no(main))
    assert row(main)["status"] == "open" and row(main)["reopened_count"] == 1
    assert row(joined)["status"] == "linked" and row(joined)["feedback"] == "not_fixed"  # Ben gets the updates again
    # Chong's report was joined too and is still waiting for an answer: the main ticket is already open again
    with get_engine().begin() as conn:
        chong = conn.execute(text("INSERT INTO complaints (resident_id, text, status, same_as, closed_at, feedback_asked_at) "
                                  "SELECT id, 'Koridor 17 gelap', 'closed', :m, now(), now() FROM residents "
                                  "WHERE telegram_user_id = :t RETURNING id"), {"m": main, "t": CHONG}).scalar_one()
    assert say(CHONG, "tidak") == MESSAGES["feedback_already_open"].format(ticket=ticket_no(main))
    assert row(main)["reopened_count"] == 1 and row(chong)["status"] == "linked"
